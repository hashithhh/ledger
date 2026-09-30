"""`ledger` CLI (vault 3.7 / build item 3.6): a thin client over the HTTP API. httpx only.

The key comes only from an environment variable (never argv). Exit codes follow the 4.3 contract:
0 ok, 1 regression (ledger run, Phase 4), 2 judge/infra/API failure (never a silent pass).
"""

import json

import httpx
import psycopg
import pytest

from ledger import cli
from ledger.config import Settings
from ledger.db import make_pool
from ledger.scoring import build_handler
from ledger.worker import run_once


def _turn(i, calls, name="search"):
    return {"turn_index": i, "input": f"FAKE q{i}", "output": f"FAKE a{i}", "expected_min_steps": 1,
            "tool_calls": [{"name": name, "arguments": {"q": f"x{i}"}}] * calls}  # fmt: skip


@pytest.fixture
def cases(live_api, monkeypatch):
    """Two pending cases on a live API; the CLI's env points at it."""
    base_url, key, _, db_url = live_api
    body = {"trace_id": "t", "turns": [_turn(0, 4), _turn(1, 4, "refund")]}
    r = httpx.post(f"{base_url}/v1/traces", json=body, headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 201
    s = Settings(database_url=db_url, scorers=("path_efficiency",), cold_start_min_samples=0)
    with psycopg.connect(db_url) as conn:  # the live app enqueued its default scorer; score path efficiency
        conn.execute("DELETE FROM jobs")
        turn_ids = [r[0] for r in conn.execute("SELECT turn_id FROM turns ORDER BY turn_index").fetchall()]
        conn.execute(
            "INSERT INTO jobs (turn_id, scorer, max_attempts) "
            "SELECT unnest(%s::text[]), 'path_efficiency', 5",
            (turn_ids,),
        )
    handler = build_handler(s)
    with make_pool(s) as pool:
        pool.wait()
        while run_once(pool, handler, "w", s):
            pass
    with psycopg.connect(db_url) as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM cases ORDER BY id").fetchall()]
    monkeypatch.setenv("LEDGER_URL", base_url)
    monkeypatch.setenv("LEDGER_API_KEY", key)
    return ids, db_url


def test_pending_lists_cases(cases, capsys):
    ids, _ = cases
    assert cli.main(["pending"]) == 0
    out = capsys.readouterr().out
    assert all(f"#{i}" in out for i in ids) and "path_efficiency" in out


def test_pending_json_is_machine_readable(cases, capsys):
    ids, _ = cases
    assert cli.main(["pending", "--json"]) == 0
    assert [c["id"] for c in json.loads(capsys.readouterr().out)] == ids


def test_show_prints_the_snapshot(cases, capsys):
    ids, _ = cases
    assert cli.main(["show", str(ids[0])]) == 0
    out = capsys.readouterr().out
    assert "FAKE q0" in out and "Expected behaviour draft" in out


def test_promote_and_discard_record_decisions_under_the_key_label(cases, capsys):
    ids, db_url = cases
    assert (
        cli.main(["promote", str(ids[0]), "--expected", "FAKE: one search", "--reason", "FAKE: loops"]) == 0
    )
    assert cli.main(["discard", str(ids[1]), "--reason", "FAKE: fine"]) == 0
    with psycopg.connect(db_url) as conn:
        rows = conn.execute("SELECT state, expected_behaviour, decided_by FROM cases ORDER BY id").fetchall()
    assert rows == [("promoted", "FAKE: one search", "test-key"), ("discarded", None, "test-key")]


def test_promote_requires_expected_behaviour(cases):
    ids, _ = cases
    with pytest.raises(SystemExit) as exc:
        cli.main(["promote", str(ids[0]), "--reason", "FAKE"])
    assert exc.value.code == 2  # argparse usage error


def test_api_errors_exit_2_with_the_message(cases, capsys):
    ids, _ = cases
    assert cli.main(["promote", str(ids[0]), "--expected", "x", "--reason", "y"]) == 0
    assert cli.main(["promote", str(ids[0]), "--expected", "x", "--reason", "y"]) == 2
    assert "already_decided" in capsys.readouterr().err


def test_missing_key_exits_2(monkeypatch, capsys):
    monkeypatch.delenv("LEDGER_API_KEY", raising=False)
    assert cli.main(["pending"]) == 2
    assert "LEDGER_API_KEY" in capsys.readouterr().err


def test_unreachable_api_exits_2(monkeypatch, capsys):
    monkeypatch.setenv("LEDGER_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("LEDGER_API_KEY", "ldg_x")
    assert cli.main(["--retries", "0", "pending"]) == 2
    assert "error" in capsys.readouterr().err.lower()


def test_the_key_is_never_accepted_on_the_command_line():
    with pytest.raises(SystemExit):
        cli.main(["--api-key", "ldg_secret", "pending"])
