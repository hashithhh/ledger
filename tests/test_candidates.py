"""Low-score detection (vault 3.1, ADR-016): a score below the case threshold becomes a pending
candidate case (ADR-001: automation proposes, a human decides). Snapshot contents: test_case_snapshot.py.
"""

import psycopg
import pytest
from conftest import make_client, make_project

from ledger.cases import case_thresholds
from ledger.config import Settings
from ledger.db import make_pool
from ledger.scoring import build_handler
from ledger.worker import run_once


def _turn(i, calls):
    return {"turn_index": i, "input": f"FAKE q{i}", "output": f"FAKE a{i}", "expected_min_steps": 1,
            "tool_calls": [{"name": "search", "arguments": {"q": "x"}}] * calls}  # fmt: skip


def _setup(db_url, turns, **settings):
    _, key = make_project(db_url, "demo", store_content=True)
    s = Settings(database_url=db_url, scorers=("path_efficiency",), cold_start_min_samples=0, **settings)
    with make_client(db_url, scorers=("path_efficiency",)) as client:
        r = client.post(
            "/v1/traces", json={"trace_id": "t", "turns": turns}, headers={"Authorization": f"Bearer {key}"}
        )
        assert r.status_code == 201
    handler = build_handler(s)
    with make_pool(s) as pool:
        pool.wait()
        while run_once(pool, handler, "w", s):
            pass
    return s


def _cases(db_url):
    with psycopg.connect(db_url) as conn:
        return conn.execute(
            "SELECT u.turn_index, c.scorer, c.state, c.score_value, c.threshold, c.expected_behaviour_draft, "
            "c.expected_behaviour, c.score_id = s.id, c.scorer_version = s.scorer_version "
            "FROM cases c JOIN turns u USING (turn_id) "
            "JOIN scores s ON s.turn_id = c.turn_id AND s.scorer = c.scorer "
            "ORDER BY u.turn_index"
        ).fetchall()


def test_scores_below_the_threshold_become_pending_candidates(db_url):
    # path efficiency = 1 / calls: 1 call -> 1.0, 2 -> 0.5 (at threshold, not below), 4 -> 0.25
    _setup(db_url, [_turn(0, 1), _turn(1, 2), _turn(2, 4)])
    rows = _cases(db_url)
    assert len(rows) == 1
    index, scorer, state, value, threshold, draft, final, same_score, same_version = rows[0]
    assert (index, scorer, state, value, threshold) == (2, "path_efficiency", "pending", 0.25, 0.5)
    assert draft.startswith("4 tool calls against an expected minimum of 1") and final is None
    assert same_score and same_version


def test_per_scorer_threshold_overrides_the_default(db_url):
    _setup(db_url, [_turn(0, 1), _turn(1, 2), _turn(2, 4)], case_thresholds=("path_efficiency=0.6",))
    assert [(r[0], r[4]) for r in _cases(db_url)] == [(1, 0.6), (2, 0.6)]


def test_candidate_creation_is_idempotent_per_turn_and_scorer(db_url):
    s = _setup(db_url, [_turn(0, 4)])
    with psycopg.connect(db_url) as conn:  # a re-queued job must not create a second case
        conn.execute("UPDATE jobs SET state = 'queued', attempts = 0, visible_at = now()")
    handler = build_handler(s)
    with make_pool(s) as pool:
        pool.wait()
        while run_once(pool, handler, "w", s):
            pass
    assert len(_cases(db_url)) == 1


def test_thresholds_parse_and_validate():
    s = Settings(
        database_url="postgresql://unused", case_threshold=0.4, case_thresholds=("groundedness=0.7",)
    )
    t = case_thresholds(s)
    assert t("groundedness") == 0.7 and t("task_completion") == 0.4
    for bad in (("groundedness",), ("groundedness=1.5",), ("groundedness=0",), ("nope=0.5",)):
        with pytest.raises(ValueError):
            case_thresholds(Settings(database_url="postgresql://unused", case_thresholds=bad))
    with pytest.raises(ValueError):
        case_thresholds(Settings(database_url="postgresql://unused", case_threshold=0.0))


def test_default_threshold_is_one_half():
    assert Settings(database_url="postgresql://unused").case_threshold == 0.5
