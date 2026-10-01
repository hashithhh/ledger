"""ADR-013b option B (accepted 2026-10-01): a reviewer supplies the replay input when promoting a case from a
metadata-only project, so the gate can re-run it. Content-stored cases keep using their stored question.

Pins: 409 without input (metadata-only), 409 with input (content-stored), 422 for a blank input, the DB CHECK,
the audit row holding a SHA-256 and never the text, attempt turns still storing no content, and an eval run
on a metadata-only project ending passed / regressed (never error). Migration 0009 round trip at the end.
"""

import hashlib
import json

import httpx
import psycopg
import pytest
from alembic import command
from conftest import _app, alembic_cfg, live_server, make_client, make_project

from ledger import cli
from ledger.config import Settings
from ledger.db import make_pool
from ledger.scoring import build_handler
from ledger.worker import run_once

SETTINGS = dict(scorers=("path_efficiency",), cold_start_min_samples=0)
QUESTION = "FAKE: how long do refunds take?"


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


def _one_pending_case(client, h, db_url, trace_id="p"):
    assert (
        client.post("/v1/traces", json={"trace_id": trace_id, "turns": [_turn(0, 4)]}, headers=h).status_code
        == 201
    )
    _drain(db_url)
    (case,) = client.get("/v1/regressions/pending", headers=h).json()["items"]
    return case


def _promote(client, h, case_id, **extra):
    body = {"expected_behaviour": "FAKE: one search call", "reason": "FAKE: loops", **extra}
    return client.post(f"/v1/regressions/{case_id}/promote", headers=h, json=body)


@pytest.fixture
def meta(db_url):
    _, key = make_project(db_url, "meta", store_content=False, label="reviewer")
    with make_client(db_url, **SETTINGS) as client:
        yield client, {"Authorization": f"Bearer {key}"}, db_url


@pytest.fixture
def stored(db_url):
    _, key = make_project(db_url, "stored", store_content=True, label="reviewer")
    with make_client(db_url, **SETTINGS) as client:
        yield client, {"Authorization": f"Bearer {key}"}, db_url


def test_metadata_only_case_needs_an_input_to_be_promoted(meta):
    client, h, db_url = meta
    case = _one_pending_case(client, h, db_url)
    r = _promote(client, h, case["id"])
    assert r.status_code == 409 and r.json()["detail"]["error"] == "replay_input_required"
    assert client.get(f"/v1/regressions/{case['id']}", headers=h).json()["state"] == "pending"


def test_blank_input_is_422(meta):
    client, h, db_url = meta
    case = _one_pending_case(client, h, db_url)
    assert _promote(client, h, case["id"], input="   ").status_code == 422


def test_promote_with_input_stores_it_and_audits_only_a_hash(meta):
    client, h, db_url = meta
    case = _one_pending_case(client, h, db_url)
    r = _promote(client, h, case["id"], input=QUESTION)
    assert r.status_code == 200 and r.json()["state"] == "promoted" and r.json()["has_replay_input"] is True
    assert "replay_input" not in r.json()  # the text is not echoed back
    with psycopg.connect(db_url) as conn:
        stored_input = conn.execute("SELECT replay_input FROM cases WHERE id = %s", (case["id"],)).fetchone()[
            0
        ]
        details = conn.execute(
            "SELECT details FROM audit_log WHERE subject = %s AND action = 'case.promote'",
            (f"case:{case['id']}",),
        ).fetchone()[0]
    assert stored_input == QUESTION
    assert details["replay_input_supplied_by_reviewer"] is True
    assert details["replay_input_sha256"] == hashlib.sha256(QUESTION.encode()).hexdigest()
    assert QUESTION not in json.dumps(details)


def test_content_stored_case_rejects_an_input(stored):
    client, h, db_url = stored
    case = _one_pending_case(client, h, db_url)
    r = _promote(client, h, case["id"], input=QUESTION)
    assert r.status_code == 409 and r.json()["detail"]["error"] == "replay_input_not_allowed"
    assert _promote(client, h, case["id"]).status_code == 200  # without input it promotes as before


def test_decide_once_still_wins_over_the_input_check(meta):
    client, h, db_url = meta
    case = _one_pending_case(client, h, db_url)
    assert _promote(client, h, case["id"], input=QUESTION).status_code == 200
    r = _promote(client, h, case["id"])  # already decided: 409 already_decided, not replay_input_required
    assert r.status_code == 409 and r.json()["detail"]["error"] == "already_decided"


def test_db_check_allows_replay_input_only_on_promoted_metadata_only_cases(meta, stored):
    _, _, db_url = meta
    client_m, h_m, _ = meta
    client_s, h_s, _ = stored
    pending_meta = _one_pending_case(client_m, h_m, db_url, "m1")
    promoted_stored = _one_pending_case(client_s, h_s, db_url, "s1")
    assert _promote(client_s, h_s, promoted_stored["id"]).status_code == 200
    for case_id, value in ((pending_meta["id"], QUESTION), (promoted_stored["id"], QUESTION)):
        with psycopg.connect(db_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE cases SET replay_input = %s WHERE id = %s", (value, case_id))
    assert _promote(client_m, h_m, pending_meta["id"], input=QUESTION).status_code == 200
    with psycopg.connect(db_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE cases SET replay_input = '  ' WHERE id = %s", (pending_meta["id"],))


@pytest.mark.parametrize(("calls", "expected_state"), [(1, "passed"), (4, "regressed")])
def test_eval_run_on_a_metadata_only_project_replays_the_supplied_input(meta, calls, expected_state):
    client, h, db_url = meta
    case = _one_pending_case(client, h, db_url)
    assert _promote(client, h, case["id"], input=QUESTION).status_code == 200
    run = client.post("/v1/eval-runs", json={"k": 1}, headers=h).json()
    assert run["cases"][0]["runnable"] is True and run["cases"][0]["input"] == QUESTION
    attempt = {"case_id": case["id"], "attempt": 1, "output": "FAKE answer", "expected_min_steps": 1,
               "tool_calls": [{"name": "search", "arguments": {"q": "x"}}] * calls}  # fmt: skip
    r = client.post(f"/v1/eval-runs/{run['id']}/results", json=attempt, headers=h)
    assert r.status_code in (200, 201), r.text
    _drain(db_url)
    got = client.get(f"/v1/eval-runs/{run['id']}", headers=h).json()
    assert got["state"] == expected_state and got["state"] != "error"
    with psycopg.connect(db_url) as conn:  # the attempt turn of a metadata-only project stores no content
        row = conn.execute(
            "SELECT content_stored, input, output, retrieved_context, tool_calls FROM turns "
            "WHERE turn_id = %s",
            (r.json()["turn_id"],),
        ).fetchone()
    assert row == (False, None, None, None, None)


def test_cli_promote_sends_the_input(db_url, monkeypatch, capsys):
    _, key = make_project(db_url, "meta", store_content=False, label="reviewer")
    with live_server(_app(db_url, **SETTINGS)) as base_url:
        h = {"Authorization": f"Bearer {key}"}
        assert (
            httpx.post(
                f"{base_url}/v1/traces", json={"trace_id": "p", "turns": [_turn(0, 4)]}, headers=h
            ).status_code
            == 201
        )
        _drain(db_url)
        (case,) = httpx.get(f"{base_url}/v1/regressions/pending", headers=h).json()["items"]
        monkeypatch.setenv("LEDGER_URL", base_url)
        monkeypatch.setenv("LEDGER_API_KEY", key)
        assert cli.main(["promote", str(case["id"]), "--expected", "FAKE", "--reason", "FAKE"]) == 2  # 409
        assert "replay_input_required" in capsys.readouterr().err
        args = ["promote", str(case["id"]), "--expected", "FAKE", "--reason", "FAKE", "--input", QUESTION]
        assert cli.main(args) == 0
    with psycopg.connect(db_url) as conn:
        assert (
            conn.execute("SELECT replay_input FROM cases WHERE id = %s", (case["id"],)).fetchone()[0]
            == QUESTION
        )


def test_migration_0009_downgrades_and_upgrades(fresh_db_url):
    cfg = alembic_cfg(fresh_db_url)
    command.upgrade(cfg, "head")

    def has_column():
        with psycopg.connect(fresh_db_url) as conn:
            return (
                conn.execute(
                    "SELECT count(*) FROM information_schema.columns WHERE table_name = 'cases' "
                    "AND column_name = 'replay_input'"
                ).fetchone()[0]
                == 1
            )

    assert has_column()
    command.downgrade(cfg, "0008")
    assert not has_column()
    command.upgrade(cfg, "head")
    assert has_column()
