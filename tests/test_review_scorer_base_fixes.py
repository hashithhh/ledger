"""DRAFT (Claude, branch draft/owner-fixes, 2026-10-04, run 6 Task 2) - owner must review and adopt.

Boundary tests for the F1-F3 policy in src/ledger/scorers/base.py (findings from run 5 Task 4):
F1 -0.0 normalised; F2 out-of-range ints raise ValueError (never OverflowError), bool is not a score;
F3 `details` validated at construction (JSON with allow_nan=False, str keys, no NUL, no lone surrogate,
at most MAX_DETAILS_DEPTH levels, at most MAX_DETAILS_BYTES of compact UTF-8 JSON), and through the real
worker a deterministic details failure dies after one call while transient errors still retry.
"""

import json
import math
import uuid
from datetime import UTC, datetime

import httpx
import psycopg
import pytest

from ledger.config import Settings
from ledger.db import make_pool
from ledger.queue import enqueue
from ledger.scorers.base import (
    MAX_DETAILS_BYTES,
    MAX_DETAILS_DEPTH,
    InvalidScore,
    NotScorable,
    Score,
    details_problem,
)
from ledger.scoring import write_score
from ledger.worker import run_once

R = "FAKE rationale"


def _compact_size(d):
    return len(json.dumps(d, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _nested(levels):
    """A details dict whose innermost container sits at depth `levels` (the top dict is depth 1)."""
    d = {}
    for _ in range(levels - 1):
        d = {"k": d}
    return d


# ---------------------------------------------------------------- F1


@pytest.mark.parametrize("value", [-0.0, 0.0, 0, -0], ids=["-0.0", "0.0", "int 0", "int -0"])
def test_zero_is_always_positive_zero(value):
    v = Score(value, R, False).value
    assert type(v) is float and v == 0.0 and math.copysign(1.0, v) == 1.0


# ---------------------------------------------------------------- F2


@pytest.mark.parametrize(
    "value",
    [2, -1, 10**400, -(10**400), 2**1024, 10**5000],
    ids=["2", "-1", "1e400", "-1e400", "2^1024", "1e5000"],
)
def test_out_of_range_int_is_a_value_error_never_overflow(value):
    with pytest.raises(ValueError) as info:
        Score(value, R, False)
    assert type(info.value) is InvalidScore  # a ValueError; in particular not OverflowError


@pytest.mark.parametrize("value", [True, False])
def test_bool_is_not_a_score(value):
    with pytest.raises(TypeError):
        Score(value, R, False)


@pytest.mark.parametrize("value", [1.7976931348623157e308, -5e-324, 1.0000000000000002])
def test_float_edges_outside_the_range_are_value_errors(value):
    with pytest.raises(ValueError):
        Score(value, R, False)


@pytest.mark.parametrize("value", [1, 1.0, 5e-324])
def test_in_range_edges_are_accepted(value):
    assert 0.0 <= Score(value, R, False).value <= 1.0


# ---------------------------------------------------------------- F3: construction


def test_invalid_score_is_both_a_value_error_and_not_scorable():
    assert issubclass(InvalidScore, ValueError) and issubclass(InvalidScore, NotScorable)


@pytest.mark.parametrize(
    ("args", "exc"),
    [((math.nan, R, False), InvalidScore), ((2.0, R, False), InvalidScore),
     ((0.5, "  ", False), InvalidScore), ((True, R, False), TypeError),
     ((0.5, None, False), TypeError), ((0.5, R, 0), TypeError)],
    ids=["nan", "2.0", "blank rationale", "bool value", "None rationale", "int flag"],
)  # fmt: skip
def test_every_value_error_is_an_invalid_score_and_type_errors_stay_type_errors(args, exc):
    with pytest.raises(exc) as info:
        Score(*args)
    assert isinstance(info.value, NotScorable) == (exc is InvalidScore)


def _cycle():
    d = {}
    d["self"] = d
    return d


BAD = {
    "object": {"x": object()},
    "datetime": {"at": datetime(2026, 10, 4, tzinfo=UTC)},
    "set": {"x": {1, 2}},
    "bytes": {"x": b"FAKE"},
    "nan": {"x": math.nan},
    "inf": {"x": math.inf},
    "-inf in a list": {"x": [1.0, -math.inf]},
    "NUL in a value": {"x": "FAKE\x00x"},
    "NUL in a key": {"FAKE\x00k": 1},
    "lone surrogate in a value": {"x": "FAKE\ud800"},
    "lone surrogate in a nested key": {"x": {"\udfff": 1}},
    "int key": {1: "FAKE"},
    "None key": {None: "FAKE"},
    "int over 4300 digits": {"x": 10**5000},
    "cycle": _cycle(),
    "too deep": _nested(MAX_DETAILS_DEPTH + 1),
    "one byte over the bound": {"x": "a" * (MAX_DETAILS_BYTES - 8 + 1)},
    "over the bound in UTF-8 bytes, under it in characters": {"x": "é" * ((MAX_DETAILS_BYTES - 8) // 2 + 1)},
    "not a dict": ["FAKE"],
    "None": None,
}


@pytest.mark.parametrize("kind", list(BAD))
def test_unstorable_details_are_refused_at_construction(kind):
    with pytest.raises(InvalidScore) as info:
        Score(0.5, R, False, BAD[kind])
    str(info.value).encode("utf-8")  # the message itself is always storable (it becomes jobs.last_error)


def test_details_exactly_at_the_size_bound_are_accepted():
    ok = {"x": "a" * (MAX_DETAILS_BYTES - 8)}
    assert _compact_size(ok) == MAX_DETAILS_BYTES
    assert Score(0.5, R, False, ok).details == ok  # run 7: == (details are now deep-copied)
    multibyte = {"x": "é" * ((MAX_DETAILS_BYTES - 8) // 2)}
    assert _compact_size(multibyte) <= MAX_DETAILS_BYTES
    Score(0.5, R, False, multibyte)


def test_details_exactly_at_the_depth_bound_are_accepted():
    assert details_problem(_nested(MAX_DETAILS_DEPTH)) is None


@pytest.mark.parametrize(
    "details",
    [
        {},
        {"n_calls": 0},
        {"problems": ["call 0 'search': tool returned an error"], "n_calls": 1, "n_correct": 0},
        {"usage": {"prompt_tokens": 10, "total_tokens": 12}, "latency_s": 0.25, "model_reported": None},
        {"cold_start": {"prior_scores": 0, "min_samples": 20}},
        {"t": (1, 2), "big": 10**4000, "neg_zero": -0.0, "unicode": "café ✓"},
    ],
    ids=["empty", "programmatic", "problems", "judge", "cold-start", "tuple-bigint-unicode"],
)
def test_ordinary_details_are_accepted(details):
    assert Score(0.5, R, False, details).details == details


# ---------------------------------------------------------------- F3: through the real worker


def _seed(db_url, max_attempts=3):
    with psycopg.connect(db_url) as conn:
        pid = conn.execute(
            "INSERT INTO projects (name) VALUES ('f3') "
            "ON CONFLICT (name) DO UPDATE SET name = 'f3' RETURNING id"
        ).fetchone()[0]
        tid = f"trace-{uuid.uuid4().hex}"
        conn.execute(
            "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) VALUES (%s, %s, %s, 1)",
            (pid, tid, b"\x00" * 32),
        )
        turn = uuid.uuid4().hex * 2
        conn.execute(
            "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored, tool_calls_meta) "
            "VALUES (%s, %s, %s, 0, false, '[]'::jsonb)",
            (turn, pid, tid),
        )
        enqueue(conn, [turn], ["path_efficiency"], max_attempts=max_attempts)
    return turn


def _drain(db_url, handler, limit=20):
    s = Settings(database_url=db_url, retry_backoff_s=0, visibility_timeout_s=300)
    with make_pool(s) as pool:
        pool.wait()
        for _ in range(limit):
            if not run_once(pool, handler, "f3-worker", s):
                return


def _state(db_url):
    with psycopg.connect(db_url) as conn:
        job = conn.execute("SELECT state, attempts, last_error FROM jobs").fetchone()
        scores = conn.execute("SELECT count(*) FROM scores").fetchone()[0]
    return job, scores


@pytest.mark.parametrize("kind", ["object", "datetime", "nan", "NUL in a value", "one byte over the bound"])
def test_bad_details_built_inside_a_scorer_die_after_one_call(db_url, kind):
    _seed(db_url, max_attempts=3)
    calls = []

    def handler(conn, job):
        calls.append(job.attempts)
        result = Score(0.5, R, False, BAD[kind])  # raises InvalidScore inside the scorer step
        return lambda c: write_score(c, job.turn_id, job.scorer, "f3-1", result)

    _drain(db_url, handler)
    (state, attempts, last_error), scores = _state(db_url)
    assert calls == [1] and (state, attempts, scores) == ("dead", 1, 0)
    assert last_error.startswith("NotScorable: ")


@pytest.mark.parametrize(
    "exc",
    [RuntimeError("FAKE transient"), httpx.ConnectError("FAKE judge unreachable"), TimeoutError("FAKE")],
    ids=["RuntimeError", "httpx.ConnectError", "TimeoutError"],
)
def test_transient_errors_still_retry_to_the_cap(db_url, exc):
    _seed(db_url, max_attempts=3)
    calls = []

    def handler(conn, job):
        calls.append(job.attempts)
        raise exc

    _drain(db_url, handler)
    (state, attempts, last_error), scores = _state(db_url)
    assert calls == [1, 2, 3] and (state, attempts, scores) == ("dead", 3, 0)
    assert last_error.startswith(type(exc).__name__)


def test_details_at_both_bounds_round_trip_through_jsonb(db_url):
    turn = _seed(db_url)
    big = {"x": "é" * ((MAX_DETAILS_BYTES - 8) // 2)}
    deep = _nested(MAX_DETAILS_DEPTH)
    with psycopg.connect(db_url) as conn:
        write_score(conn, turn, "path_efficiency", "f3-big", Score(0.5, R, False, big))
        write_score(conn, turn, "path_efficiency", "f3-deep", Score(0.5, R, False, deep))
        rows = dict(conn.execute("SELECT scorer_version, details FROM scores").fetchall())
    assert rows == {"f3-big": big, "f3-deep": deep}


# End to end on the production path: scoring.build_handler (real scorer registry, load_turn, persist) +
# worker.run_once + queue.py on Postgres. A real registered scorer returns unstorable details; expected: the
# scorer is called ONCE and the job is dead, not retried to the cap.
@pytest.mark.parametrize("kind", ["object", "nan", "lone surrogate in a value"])
def test_production_handler_kills_bad_details_after_one_scorer_call(db_url, monkeypatch, kind):
    from ledger.scorers.programmatic import PathEfficiencyScorer
    from ledger.scoring import build_handler

    calls = []

    def bad_score(self, turn):
        calls.append(turn.turn_id)
        return Score(0.5, R, False, BAD[kind])

    monkeypatch.setattr(PathEfficiencyScorer, "score", bad_score)
    turn = _seed(db_url, max_attempts=3)
    s = Settings(
        database_url=db_url, scorers=("path_efficiency",), retry_backoff_s=0, visibility_timeout_s=300
    )
    handler = build_handler(s)
    with make_pool(s) as pool:
        pool.wait()
        for _ in range(10):
            if not run_once(pool, handler, "f3-e2e", s):
                break
    (state, attempts, last_error), scores = _state(db_url)
    assert calls == [turn], f"scorer called {len(calls)} times"
    assert (state, attempts, scores) == ("dead", 1, 0)
    assert last_error.startswith("NotScorable: ")
