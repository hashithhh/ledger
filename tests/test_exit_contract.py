"""Exit-code contract (vault 4.3, ADR-019): 0 no regression, 1 regression, 2 judge/infra failure.

A scorer that cannot score (dead job: judge down, retries exhausted) makes the run `error` -> exit 2,
never a silent pass. A confirmed regression outranks an infra error -> exit 1.
Also `ledger diff A B`: what changed between two gate runs.
"""

import psycopg
import pytest
from conftest import _app, live_server, make_project

from ledger import cli
from ledger.client import LedgerClient
from ledger.config import Settings
from ledger.db import make_pool
from ledger.scoring import build_handler
from ledger.worker import run_once

SETTINGS = dict(scorers=("path_efficiency",), cold_start_min_samples=0)


def _turn(i, calls):
    return {"turn_index": i, "input": f"FAKE question {i}", "output": "FAKE", "expected_min_steps": 1,
            "tool_calls": [{"name": "search", "arguments": {"q": "x"}}] * calls}  # fmt: skip


def _drain(db_url):
    s = Settings(database_url=db_url, **SETTINGS)
    handler = build_handler(s)
    with make_pool(s) as pool:
        pool.wait()
        while run_once(pool, handler, "w", s):
            pass


@pytest.fixture
def api(db_url, monkeypatch):
    """A live API with two promoted cases; the CLI env points at it."""
    _, key = make_project(db_url, "demo", store_content=True, label="ci")
    with live_server(_app(db_url, **SETTINGS)) as base_url, LedgerClient(base_url, key) as client:
        client.post_trace({"trace_id": "prod", "turns": [_turn(0, 4), _turn(1, 4)]})
        _drain(db_url)
        ids = [c["id"] for c in client.request("GET", "/v1/regressions/pending")["items"]]
        decision = {"expected_behaviour": "FAKE: one call", "reason": "FAKE"}
        for cid in ids:
            client.request("POST", f"/v1/regressions/{cid}/promote", json=decision)
        monkeypatch.setenv("LEDGER_URL", base_url)
        monkeypatch.setenv("LEDGER_API_KEY", key)
        yield client, ids, db_url


def _gate(client, db_url, calls_per_case, kill_jobs_for=()):
    """One k=1 run; calls_per_case[i] tool calls for case i; optionally kill some scoring jobs."""
    run = client.request("POST", "/v1/eval-runs", json={"k": 1})
    for case, calls in zip(run["cases"], calls_per_case, strict=True):
        body = {"case_id": case["case_id"], "attempt": 1, "output": "FAKE", "expected_min_steps": 1,
                "tool_calls": [{"name": "search", "arguments": {"q": "x"}}] * calls}  # fmt: skip
        client.request("POST", f"/v1/eval-runs/{run['id']}/results", json=body)
    with psycopg.connect(db_url) as conn:
        for index in kill_jobs_for:  # the judge/scorer failed for good on this case's attempt
            conn.execute(
                "UPDATE jobs SET state = 'dead', last_error = 'FAKE judge 503' WHERE turn_id = "
                "(SELECT turn_id FROM eval_run_attempts WHERE run_id = %s AND case_id = %s)",
                (run["id"], run["cases"][index]["case_id"]),
            )
    _drain(db_url)
    return client.request("GET", f"/v1/eval-runs/{run['id']}")


def test_state_to_exit_code_mapping_is_the_contract():
    assert (cli.EXIT_OK, cli.EXIT_REGRESSION, cli.EXIT_INFRA) == (0, 1, 2)
    assert cli.EXIT_FOR_STATE == {"passed": 0, "regressed": 1, "error": 2}


def test_a_scorer_failure_is_an_error_never_a_pass(api):
    client, _, db_url = api
    run = _gate(client, db_url, [1, 1], kill_jobs_for=[1])
    assert run["state"] == "error" and run["summary"]["error"] == 1
    assert run["cases"][1]["attempts"][0]["status"] == "error"


def test_a_regression_outranks_a_scorer_failure(api):
    client, _, db_url = api
    run = _gate(client, db_url, [4, 1], kill_jobs_for=[1])
    assert run["state"] == "regressed"


def test_diff_reports_what_changed_between_two_runs(api, capsys):
    client, ids, db_url = api
    before = _gate(client, db_url, [1, 1])  # both pass
    after = _gate(client, db_url, [1, 4])  # the second case regressed
    assert cli.main(["diff", str(before["id"]), str(after["id"])]) == 0
    out = capsys.readouterr().out
    assert f"case #{ids[1]}: pass -> fail" in out
    assert f"case #{ids[0]}:" not in out  # unchanged cases are counted, not listed
    assert "1 changed, 1 unchanged" in out


def test_diff_of_an_unknown_run_exits_2(api, capsys):
    assert cli.main(["diff", "999998", "999999"]) == 2
    assert "error" in capsys.readouterr().err
