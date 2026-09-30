"""Cold-start guard (vault 2.10, ADR-015): below a minimum sample count, scores are visibly low_confidence.

Counted per (project, scorer) over scores already written; the guard never changes a value, only
flags it and says why in the rationale.
"""

import psycopg
from conftest import make_client, make_project

from ledger.config import Settings
from ledger.db import make_pool
from ledger.scorers.base import Score
from ledger.scoring import apply_cold_start, build_handler
from ledger.worker import run_once


def _ingest(client, key, trace_id, n):
    turns = [
        {"turn_index": i, "input": "FAKE q", "output": "FAKE a", "expected_min_steps": 1,
         "tool_calls": [{"name": "search", "arguments": {"q": "x"}}]}
        for i in range(n)
    ]  # fmt: skip
    r = client.post(
        "/v1/traces", json={"trace_id": trace_id, "turns": turns}, headers={"Authorization": f"Bearer {key}"}
    )
    assert r.status_code == 201


def _drain(settings):
    handler = build_handler(settings)
    with make_pool(settings) as pool:
        pool.wait()
        while run_once(pool, handler, "w", settings):
            pass


def _scores(db_url):
    with psycopg.connect(db_url) as conn:
        return conn.execute(
            "SELECT u.turn_index, s.low_confidence, s.rationale, s.details, s.value FROM scores s "
            "JOIN turns u USING (turn_id) ORDER BY u.turn_index"
        ).fetchall()


def test_the_first_scores_of_a_scorer_in_a_project_are_low_confidence(db_url):
    _, key = make_project(db_url, "demo", store_content=True)
    settings = Settings(database_url=db_url, scorers=("path_efficiency",), cold_start_min_samples=3)
    with make_client(db_url, scorers=("path_efficiency",)) as client:
        _ingest(client, key, "t", 5)
    _drain(settings)
    rows = _scores(db_url)
    assert [r[1] for r in rows] == [True, True, True, False, False]
    for _, _low, rationale, details, value in rows[:3]:
        assert "Cold start" in rationale and details["cold_start"]["min_samples"] == 3 and value == 1.0
    assert [r[3]["cold_start"]["prior_scores"] for r in rows[:3]] == [0, 1, 2]
    assert all("cold_start" not in r[3] and "Cold start" not in r[2] for r in rows[3:])


def test_counts_are_per_project_and_per_scorer(db_url):
    pid, _ = make_project(db_url, "demo", store_content=True)
    other, _ = make_project(db_url, "other", store_content=True, label="k2")
    ok = Score(0.8, "FAKE fine", False, {})
    with psycopg.connect(db_url) as conn:
        conn.execute(
            "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) VALUES (%s, 't', %s, 3)",
            (pid, b"\x00" * 32),
        )
        for i in range(3):
            conn.execute(
                "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored) "
                "VALUES (%s, %s, 't', %s, true)",
                (f"{i:064x}", pid, i),
            )
            conn.execute(
                "INSERT INTO scores (turn_id, scorer, scorer_version, value, rationale, low_confidence) "
                "VALUES (%s, 'path_efficiency', 'v', 0.5, 'FAKE', false)",
                (f"{i:064x}",),
            )
        assert apply_cold_start(conn, pid, "path_efficiency", ok, 3).low_confidence is False
        assert apply_cold_start(conn, pid, "task_completion", ok, 3).low_confidence is True
        assert apply_cold_start(conn, other, "path_efficiency", ok, 3).low_confidence is True


def test_a_scorer_flagged_low_confidence_stays_flagged_after_cold_start(db_url):
    pid, _ = make_project(db_url, "demo")
    flagged = Score(0.5, "FAKE unsure", True, {"n_calls": 0})
    with psycopg.connect(db_url) as conn:
        assert apply_cold_start(conn, pid, "path_efficiency", flagged, 0) == flagged


def test_the_guard_keeps_value_and_details_and_never_empties_the_rationale(db_url):
    pid, _ = make_project(db_url, "demo")
    s = Score(0.25, "FAKE rationale.", False, {"n_calls": 4})
    with psycopg.connect(db_url) as conn:
        guarded = apply_cold_start(conn, pid, "path_efficiency", s, 30)
    assert guarded.value == 0.25 and guarded.details["n_calls"] == 4
    assert guarded.rationale.startswith("FAKE rationale.") and "0 earlier" in guarded.rationale


def test_default_minimum_comes_from_settings():
    assert Settings(database_url="postgresql://unused").cold_start_min_samples == 30
