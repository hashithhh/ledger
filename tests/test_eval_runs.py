"""Run a case (vault 4.1): re-invoke the agent-under-test on each promoted case's input, re-score with
the SAME scorer, compare to the case's threshold. The CLI drives the agent; the server scores.

POST /v1/eval-runs                    snapshot the promoted suite -> run id + cases (input, scorer, threshold)
POST /v1/eval-runs/{id}/results       one attempt's agent output -> a turn scored by the case's scorer only
GET  /v1/eval-runs/{id}               per-attempt scores, per-case verdicts, run verdict
"""

import psycopg
import pytest
from alembic import command
from conftest import alembic_cfg, make_client, make_project

from ledger.cli import EXIT_FOR_STATE
from ledger.config import Settings
from ledger.db import make_pool
from ledger.scoring import build_handler
from ledger.worker import run_once

SETTINGS = dict(scorers=("path_efficiency",), cold_start_min_samples=0)


def _turn(i, calls):
    return {"turn_index": i, "input": f"FAKE question {i}", "output": f"FAKE a{i}", "expected_min_steps": 1,
            "tool_calls": [{"name": "search", "arguments": {"q": f"x{i}"}}] * calls}  # fmt: skip


def _drain(db_url):
    s = Settings(database_url=db_url, **SETTINGS)
    handler = build_handler(s)
    with make_pool(s) as pool:
        pool.wait()
        while run_once(pool, handler, "w", s):
            pass


def _attempt(case_id, attempt, calls, **extra):
    body = {"case_id": case_id, "attempt": attempt, "output": "FAKE answer", "expected_min_steps": 1,
            "tool_calls": [{"name": "search", "arguments": {"q": "x"}}] * calls}  # fmt: skip
    body.update(extra)
    return body


@pytest.fixture
def suite(db_url):
    """Two promoted cases (path efficiency 0.25 < 0.5) and one pending case that is NOT in the suite."""
    _, key = make_project(db_url, "demo", store_content=True, label="ci")
    h = {"Authorization": f"Bearer {key}"}
    with make_client(db_url, **SETTINGS) as client:
        body = {"trace_id": "prod", "turns": [_turn(0, 4), _turn(1, 4), _turn(2, 4)]}
        assert client.post("/v1/traces", json=body, headers=h).status_code == 201
        _drain(db_url)
        ids = [c["id"] for c in client.get("/v1/regressions/pending", headers=h).json()["items"]]
        for cid in ids[:2]:
            decision = {"expected_behaviour": "FAKE: one search call", "reason": "FAKE"}
            r = client.post(f"/v1/regressions/{cid}/promote", headers=h, json=decision)
            assert r.status_code == 200
        yield client, h, ids, db_url


def test_a_run_snapshots_the_promoted_suite(suite):
    client, h, ids, _ = suite
    r = client.post("/v1/eval-runs", json={"k": 1, "label": "pr-7", "agent": "FAKE agent"}, headers=h)
    assert r.status_code == 201
    run = r.json()
    assert [c["case_id"] for c in run["cases"]] == ids[:2]  # pending case 3 is not in the suite
    case = run["cases"][0]
    assert (case["scorer"], case["threshold"], case["input"]) == ("path_efficiency", 0.5, "FAKE question 0")
    assert case["expected_behaviour"] == "FAKE: one search call" and case["runnable"] is True
    assert (run["k"], run["state"], run["created_by"]) == (1, "running", "ci")


def test_fixed_agent_passes_and_the_run_passes(suite):
    client, h, ids, db_url = suite
    run = client.post("/v1/eval-runs", json={"k": 1}, headers=h).json()
    for case in run["cases"]:
        assert client.post(f"/v1/eval-runs/{run['id']}/results", json=_attempt(case["case_id"], 1, 1),
                           headers=h).status_code == 201  # fmt: skip
    assert client.get(f"/v1/eval-runs/{run['id']}", headers=h).json()["state"] == "running"  # not scored yet
    _drain(db_url)
    got = client.get(f"/v1/eval-runs/{run['id']}", headers=h).json()
    assert got["state"] == "passed" and got["summary"] == {"passed": 2, "failed": 0, "error": 0, "pending": 0}
    attempt = got["cases"][0]["attempts"][0]
    assert (attempt["status"], attempt["value"], attempt["passed"]) == ("scored", 1.0, True)
    assert attempt["scorer_version"] == "prog-path_efficiency/v2" and attempt["rationale"]


def test_the_same_failure_regresses_the_run(suite):
    client, h, ids, db_url = suite
    run = client.post("/v1/eval-runs", json={"k": 1}, headers=h).json()
    first, second = run["cases"]
    client.post(f"/v1/eval-runs/{run['id']}/results", json=_attempt(first["case_id"], 1, 1), headers=h)
    client.post(f"/v1/eval-runs/{run['id']}/results", json=_attempt(second["case_id"], 1, 4), headers=h)
    _drain(db_url)
    got = client.get(f"/v1/eval-runs/{run['id']}", headers=h).json()
    assert got["state"] == "regressed"
    assert [c["verdict"] for c in got["cases"]] == ["pass", "fail"]
    assert got["failing_cases"] == [second["case_id"]]


def test_an_agent_crash_is_a_failed_attempt_not_a_pass(suite):
    client, h, ids, db_url = suite
    run = client.post("/v1/eval-runs", json={"k": 1}, headers=h).json()
    for case in run["cases"]:
        body = _attempt(case["case_id"], 1, 0, output=None, agent_error="TimeoutError: FAKE")
        assert client.post(f"/v1/eval-runs/{run['id']}/results", json=body, headers=h).status_code == 201
    _drain(db_url)  # nothing to score: agent errors are not sent to the scorer
    got = client.get(f"/v1/eval-runs/{run['id']}", headers=h).json()
    assert got["state"] == "regressed"
    assert got["cases"][0]["attempts"][0]["status"] == "agent_error"


def test_eval_turns_are_scored_by_the_case_scorer_only_and_never_propose_cases(suite):
    client, h, ids, db_url = suite
    with psycopg.connect(db_url) as conn:
        cases_before = conn.execute("SELECT count(*) FROM cases").fetchone()[0]
    run = client.post("/v1/eval-runs", json={"k": 1}, headers=h).json()
    for case in run["cases"]:
        client.post(f"/v1/eval-runs/{run['id']}/results", json=_attempt(case["case_id"], 1, 4), headers=h)
    _drain(db_url)
    with psycopg.connect(db_url) as conn:
        assert conn.execute("SELECT count(*) FROM cases").fetchone()[0] == cases_before
        scorers = conn.execute(
            "SELECT DISTINCT j.scorer FROM jobs j JOIN turns t USING (turn_id) "
            "WHERE t.metadata ? 'ledger_eval_run'"
        ).fetchall()
    assert scorers == [("path_efficiency",)]


def test_results_are_idempotent_and_validated(suite):
    client, h, ids, _ = suite
    run = client.post("/v1/eval-runs", json={"k": 1}, headers=h).json()
    cid = run["cases"][0]["case_id"]
    url = f"/v1/eval-runs/{run['id']}/results"
    assert client.post(url, json=_attempt(cid, 1, 1), headers=h).status_code == 201
    replay = client.post(url, json=_attempt(cid, 1, 1), headers=h)
    assert replay.status_code == 201 and replay.headers.get("Idempotent-Replay") == "true"
    assert client.post(url, json=_attempt(cid, 1, 3), headers=h).status_code == 409  # different payload
    assert client.post(url, json=_attempt(cid, 2, 1), headers=h).status_code == 422  # attempt > k
    assert client.post(url, json=_attempt(ids[2], 1, 1), headers=h).status_code == 404  # not in this run


def test_runs_are_project_scoped(suite):
    client, h, ids, db_url = suite
    run = client.post("/v1/eval-runs", json={"k": 1}, headers=h).json()
    _, other = make_project(db_url, "other", store_content=True, label="k2")
    h2 = {"Authorization": f"Bearer {other}"}
    assert client.get(f"/v1/eval-runs/{run['id']}", headers=h2).status_code == 404
    body = _attempt(run["cases"][0]["case_id"], 1, 1)
    assert client.post(f"/v1/eval-runs/{run['id']}/results", json=body, headers=h2).status_code == 404
    assert client.post("/v1/eval-runs", json={"k": 1}, headers=h2).json()["cases"] == []


def test_an_empty_suite_passes_immediately(db_url):
    _, key = make_project(db_url, "empty", store_content=True)
    with make_client(db_url, **SETTINGS) as client:
        run = client.post("/v1/eval-runs", json={"k": 1}, headers={"Authorization": f"Bearer {key}"}).json()
    assert run["cases"] == [] and run["state"] == "passed"


def test_a_case_without_any_input_is_unrunnable_and_errors_the_run(db_url):
    """ADR-013 x vault 4.1, updated for ADR-013b (option B, 2026-10-01): promoting a metadata-only case now
    REQUIRES a replay input (409 otherwise; see tests/test_replay_input.py). A promoted case that still has no
    input at all (promoted before migration 0009) has no question to replay -> error, never a pass."""
    _, key = make_project(db_url, "meta", store_content=False, label="ci")
    h = {"Authorization": f"Bearer {key}"}
    with make_client(db_url, **SETTINGS) as client:
        client.post("/v1/traces", json={"trace_id": "p", "turns": [_turn(0, 4)]}, headers=h)
        _drain(db_url)
        (case,) = client.get("/v1/regressions/pending", headers=h).json()["items"]
        r = client.post(f"/v1/regressions/{case['id']}/promote", headers=h,
                        json={"expected_behaviour": "FAKE", "reason": "FAKE"})  # fmt: skip
        assert r.status_code == 409 and r.json()["detail"]["error"] == "replay_input_required"
        with psycopg.connect(db_url) as conn:  # a legacy promotion, as made before migration 0009
            conn.execute(
                "UPDATE cases SET state = 'promoted', expected_behaviour = 'FAKE', decided_by = 'ci', "
                "decided_at = now(), decision_reason = 'FAKE: legacy' WHERE id = %s",
                (case["id"],),
            )
        run = client.post("/v1/eval-runs", json={"k": 1}, headers=h).json()
        assert run["cases"][0]["runnable"] is False and run["cases"][0]["input"] is None
        got = client.get(f"/v1/eval-runs/{run['id']}", headers=h).json()
    assert got["state"] == "error" and got["cases"][0]["verdict"] == "error"
    assert "no stored input" in got["cases"][0]["reason"]


def test_changed_scorer_version_cannot_silently_pass_a_gate(suite):
    client, headers, _, db_url = suite
    run = client.post("/v1/eval-runs", json={"k": 1}, headers=headers).json()
    for case in run["cases"]:
        assert (
            client.post(
                f"/v1/eval-runs/{run['id']}/results",
                json=_attempt(case["case_id"], 1, 1),
                headers=headers,
            ).status_code
            == 201
        )
    _drain(db_url)
    # Simulate a worker deployed with different logic before the run is read.
    with psycopg.connect(db_url) as conn:
        conn.execute(
            "UPDATE scores SET scorer_version = 'prog-path_efficiency/v3' "
            "WHERE turn_id IN (SELECT turn_id FROM eval_run_attempts WHERE run_id = %s)",
            (run["id"],),
        )
    result = client.get(f"/v1/eval-runs/{run['id']}", headers=headers).json()
    assert result["state"] == "error"
    assert EXIT_FOR_STATE[result["state"]] == 2
    assert all(case["attempts"][0]["passed"] is None for case in result["cases"])


def test_run_freezes_scorer_version_and_worker_refuses_a_different_version(suite):
    client, headers, _, db_url = suite
    with psycopg.connect(db_url) as conn:
        conn.execute("UPDATE cases SET scorer_version = 'prog-path_efficiency/retired'")
    run = client.post("/v1/eval-runs", json={"k": 1}, headers=headers).json()
    assert all(case["scorer_version"] == "prog-path_efficiency/retired" for case in run["cases"])
    # Editing the source case cannot change a frozen run.
    with psycopg.connect(db_url) as conn:
        conn.execute("UPDATE cases SET scorer_version = 'prog-path_efficiency/v2'")
    for case in run["cases"]:
        assert (
            client.post(
                f"/v1/eval-runs/{run['id']}/results",
                json=_attempt(case["case_id"], 1, 1),
                headers=headers,
            ).status_code
            == 201
        )
    _drain(db_url)
    result = client.get(f"/v1/eval-runs/{run['id']}", headers=headers).json()
    assert result["state"] == "error"
    assert EXIT_FOR_STATE[result["state"]] == 2
    assert all(case["scorer_version"] == "prog-path_efficiency/retired" for case in result["cases"])
    with psycopg.connect(db_url) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM scores WHERE turn_id IN "
                "(SELECT turn_id FROM eval_run_attempts WHERE run_id = %s)",
                (run["id"],),
            ).fetchone()[0]
            == 0
        )
        jobs = conn.execute(
            "SELECT state, attempts, last_error FROM jobs WHERE turn_id IN "
            "(SELECT turn_id FROM eval_run_attempts WHERE run_id = %s)",
            (run["id"],),
        ).fetchall()
    assert all(state == "dead" and attempts == 1 and "version" in error for state, attempts, error in jobs)


def test_migration_0010_backfills_existing_runs_and_roundtrips(suite):
    client, headers, _, db_url = suite
    run = client.post("/v1/eval-runs", json={"k": 1}, headers=headers).json()
    cfg = alembic_cfg(db_url)
    command.downgrade(cfg, "0009")
    command.upgrade(cfg, "head")
    with psycopg.connect(db_url) as conn:
        rows = conn.execute(
            "SELECT scorer_version FROM eval_run_cases WHERE run_id = %s", (run["id"],)
        ).fetchall()
    assert rows == [("prog-path_efficiency/v2",)] * 2


def test_matching_version_wins_over_a_newer_incompatible_score(suite):
    client, headers, _, db_url = suite
    run = client.post("/v1/eval-runs", json={"k": 1}, headers=headers).json()
    for case in run["cases"]:
        client.post(
            f"/v1/eval-runs/{run['id']}/results", json=_attempt(case["case_id"], 1, 1), headers=headers
        )
    _drain(db_url)
    with psycopg.connect(db_url) as conn:
        conn.execute(
            "INSERT INTO scores (turn_id, scorer, scorer_version, value, rationale, low_confidence) "
            "SELECT turn_id, scorer, 'prog-path_efficiency/v3', 0, 'FAKE changed scorer', false "
            "FROM scores WHERE turn_id IN "
            "(SELECT turn_id FROM eval_run_attempts WHERE run_id = %s)",
            (run["id"],),
        )
    result = client.get(f"/v1/eval-runs/{run['id']}", headers=headers).json()
    assert result["state"] == "passed"
    assert all(case["attempts"][0]["scorer_version"] == "prog-path_efficiency/v2" for case in result["cases"])


def test_runs_are_listed_newest_first_and_only_for_their_project(suite):
    client, h, _, db_url = suite
    ids = [
        client.post("/v1/eval-runs", json={"k": 1, "label": f"pr-{i}"}, headers=h).json()["id"]
        for i in range(3)
    ]
    first = client.get("/v1/eval-runs?limit=2", headers=h).json()
    assert [r["id"] for r in first["items"]] == ids[:0:-1] and first["next_before_id"] == ids[1]
    assert first["items"][0]["label"] == "pr-2" and first["items"][0]["state"] == "running"
    rest = client.get(f"/v1/eval-runs?limit=2&before_id={first['next_before_id']}", headers=h).json()
    assert [r["id"] for r in rest["items"]] == ids[:1] and rest["next_before_id"] is None
    _, other = make_project(db_url, "other")
    assert client.get("/v1/eval-runs", headers={"Authorization": f"Bearer {other}"}).json()["items"] == []
    cases = client.get("/v1/stats", headers=h).json()["cases"]
    assert cases == {"pending": 1, "promoted": 2, "discarded": 0, "duplicate": 0}
