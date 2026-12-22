"""Metadata-only projects (ADR-026): different calls to one tool are not repeats, and a scorer upgrade has a
way forward for cases that are pinned to the old version."""

import dataclasses

import psycopg
import pytest
from conftest import make_client, make_project

from ledger import admin
from ledger.config import Settings
from ledger.db import make_pool
from ledger.scorers.base import TurnView
from ledger.scorers.programmatic import PathEfficiencyScorer
from ledger.scoring import build_handler
from ledger.toolcalls import call_metadata
from ledger.worker import run_once

SETTINGS = dict(scorers=("path_efficiency",), cold_start_min_samples=0)


def _calls(*queries, **extra):
    return [{"name": "search", "arguments": {"q": q}, "result": "FAKE", **extra} for q in queries]


def _view(calls, stored):
    return TurnView(
        turn_id="0" * 64, project_id=1, content_stored=stored, input=None, output=None,
        retrieved_context=None, tool_calls=calls if stored else None, tool_calls_meta=call_metadata(calls),
        tools_declared=[], agent_model=None, expected_min_steps=None, metadata={},
    )  # fmt: skip


def test_call_metadata_says_which_calls_are_equal_and_nothing_else():
    meta = call_metadata(_calls("a", "b", "a", "a") + [{"name": "open", "arguments": {"q": "a"}}])
    assert [m["repeat_of"] for m in meta] == [None, None, 0, 0, None]
    assert {k for m in meta for k in m} == {"name", "error", "duration_ms", "repeat_of"}
    same = [{"name": "s", "arguments": {"a": 1, "b": 2}}, {"name": "s", "arguments": {"b": 2, "a": 1}}]
    assert call_metadata(same)[1]["repeat_of"] == 0  # the order of keys does not matter


@pytest.mark.parametrize("queries", [("a", "b", "c", "d"), ("a", "a", "a", "b"), ("a",), ()])
def test_the_score_is_the_same_with_and_without_stored_content(queries):
    calls = _calls(*queries)
    with_content = PathEfficiencyScorer().score(_view(calls, True))
    without = PathEfficiencyScorer().score(_view(calls, False))
    assert with_content == without


def test_a_turn_from_before_repeat_of_is_not_guessed_at():
    view = _view(_calls("a", "a", "b"), False)
    old = [{k: v for k, v in m.items() if k != "repeat_of"} for m in view.tool_calls_meta]
    old[2]["error"] = True
    got = PathEfficiencyScorer().score(dataclasses.replace(view, tool_calls_meta=old))
    assert got.value == pytest.approx(2 / 3) and "could not be told apart" in got.rationale


def _drain(db_url):
    s = Settings(database_url=db_url, **SETTINGS)
    with make_pool(s) as pool:
        pool.wait()
        while run_once(pool, build_handler(s), "w", s):
            pass


def test_four_different_searches_do_not_raise_a_case(db_url):
    """This used to score 0.25 and send a good answer to the reviewer as a failure."""
    _, key = make_project(db_url, "demo", store_content=False)
    h = {"Authorization": f"Bearer {key}"}
    with make_client(db_url, **SETTINGS) as client:
        for trace, queries in (("good", "abcd"), ("loop", "aaaa")):
            body = {"trace_id": trace, "turns": [{"turn_index": 0, "tool_calls": _calls(*queries)}]}
            assert client.post("/v1/traces", json=body, headers=h).status_code == 201
        _drain(db_url)
        pending = client.get("/v1/regressions/pending", headers=h).json()["items"]
    with psycopg.connect(db_url) as conn:
        scores = dict(
            conn.execute("SELECT t.trace_id, s.value FROM scores s JOIN turns t USING (turn_id)").fetchall()
        )
    assert scores == {"good": 1.0, "loop": 0.25} and len(pending) == 1


def test_upgrade_cases_lets_an_old_suite_run_under_a_new_scorer(db_url):
    _, key = make_project(db_url, "demo", store_content=True)
    h = {"Authorization": f"Bearer {key}"}
    current = PathEfficiencyScorer.version
    with make_client(db_url, **SETTINGS) as client:
        turn = {"turn_index": 0, "input": "FAKE q", "tool_calls": _calls(*"aaaa")}
        client.post("/v1/traces", json={"trace_id": "t", "turns": [turn]}, headers=h)
        _drain(db_url)
        (case,) = client.get("/v1/regressions/pending", headers=h).json()["items"]
        body = {"expected_behaviour": "FAKE", "reason": "FAKE"}
        client.post(f"/v1/regressions/{case['id']}/promote", json=body, headers=h)
        with psycopg.connect(db_url) as conn:
            conn.execute("UPDATE cases SET scorer_version = 'prog-path_efficiency/v1'")

        def gate():
            run = client.post("/v1/eval-runs", json={"k": 1}, headers=h).json()["id"]
            answer = {"case_id": case["id"], "attempt": 1, "output": "FAKE", "tool_calls": _calls("a")}
            assert client.post(f"/v1/eval-runs/{run}/results", json=answer, headers=h).status_code == 201
            _drain(db_url)
            return client.get(f"/v1/eval-runs/{run}", headers=h).json()["state"]

        assert gate() == "error"
        with psycopg.connect(db_url) as conn:
            assert admin.upgrade_cases(conn, "demo", "prog-path_efficiency/v1", current, "FAKE: v2") == 1
        assert gate() == "passed"
    with psycopg.connect(db_url) as conn:
        action, details = conn.execute(
            "SELECT action, details FROM audit_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert action == "case.upgrade"
        assert details == {"from": "prog-path_efficiency/v1", "to": current, "cases": 1}
        for old, new, message in (
            ("prog-path_efficiency/v1", current, "versions in use: " + current),
            (current, current, "not an upgrade"),
            (current, "prog-tool_call_correctness/v2", "not an upgrade"),
        ):
            with pytest.raises(admin.AdminError, match=message):
                admin.upgrade_cases(conn, "demo", old, new, "FAKE")
