"""DRAFT (Claude, branch draft/owner-fixes, 2026-10-03) - owner must review and adopt.

Run-5 Task 4: adversarial tests for the PASSING owner modules (identity.py, queue.py, scorers/base.py) and the
ingest paths that use them, for edge cases the contract sheets list but no test pinned. The owner modules are
NOT changed. Each test asserts the safer behaviour named in docs/review/owner-rewrite-contract-sheets.md; a
failure here is a FINDING (input, expected, actual), reported in BUILD_STATE.md, not fixed.
"""

import math
import threading
import unicodedata
import uuid
from datetime import UTC, datetime

import httpx
import psycopg
import pytest
from conftest import _app, live_server, make_project
from fastapi.testclient import TestClient
from pydantic import ValidationError

from ledger.admin import AdminError, create_project
from ledger.config import Settings
from ledger.db import make_pool
from ledger.queue import enqueue
from ledger.schema import TracePayload
from ledger.scorers import NEEDS_CONTENT
from ledger.scorers.base import Score
from ledger.scorers.llm import GroundednessScorer, TaskCompletionScorer
from ledger.scorers.programmatic import PathEfficiencyScorer, ToolCallCorrectnessScorer
from ledger.scoring import write_score
from ledger.worker import run_once

CAFE_NFC, CAFE_NFD = unicodedata.normalize("NFC", "café"), unicodedata.normalize("NFD", "café")


def seed(db_url, n=1, scorer="path_efficiency", max_attempts=5):
    """n turns of one synthetic trace, one job each (helper copied, not imported, from the review tests)."""
    with psycopg.connect(db_url) as conn:
        pid = conn.execute(
            "INSERT INTO projects (name) VALUES ('adv') "
            "ON CONFLICT (name) DO UPDATE SET name = 'adv' RETURNING id"
        ).fetchone()[0]
        tid = f"trace-{uuid.uuid4().hex}"
        conn.execute(
            "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) VALUES (%s, %s, %s, %s)",
            (pid, tid, b"\x00" * 32, n),
        )
        ids = [uuid.uuid4().hex * 2 for _ in range(n)]
        for i, turn in enumerate(ids):
            conn.execute(
                "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored, "
                "tool_calls_meta, expected_min_steps) VALUES (%s, %s, %s, %s, false, '[]'::jsonb, 1)",
                (turn, pid, tid, i),
            )
        enqueue(conn, ids, [scorer], max_attempts=max_attempts)
    return ids


def _jobs(db_url):
    with psycopg.connect(db_url) as conn:
        return conn.execute("SELECT state, attempts, last_error FROM jobs ORDER BY id").fetchall()


def _drain(db_url, handler, s, limit=20):
    """Call the real worker step until nothing is claimable (bounded)."""
    with make_pool(s) as pool:
        pool.wait()
        for _ in range(limit):
            if not run_once(pool, handler, "adv-worker", s):
                return


# ---------------------------------------------------------------- identity: NFC vs NFD project names


# Contract 1.2 / 1.4 Q4: the same visible name in NFC and NFD would give different turn ids. Expected: the
# service never lets such names reach turn_id: project names and trace ids are ASCII-only, so both are
# refused.
@pytest.mark.parametrize("name", [CAFE_NFC, CAFE_NFD], ids=["NFC", "NFD"])
def test_non_ascii_project_name_is_refused(db_url, name):
    # admin.create_project turns the table's CHECK violation into AdminError("invalid project name ...").
    with psycopg.connect(db_url) as conn, pytest.raises(AdminError, match="invalid project name"):
        create_project(conn, name, False, "adversarial test")
    with psycopg.connect(db_url) as conn:
        assert conn.execute("SELECT count(*) FROM projects").fetchone()[0] == 0


@pytest.mark.parametrize("trace_id", [CAFE_NFC, CAFE_NFD], ids=["NFC", "NFD"])
def test_non_ascii_trace_id_is_refused(trace_id):
    with pytest.raises(ValidationError):
        TracePayload.model_validate({"trace_id": trace_id, "turns": [{"turn_index": 0}]})


# ---------------------------------------------------------------- queue: max_attempts edge values


# Contract 4.2: a cap of one attempt. Expected: via the real worker, one failure -> dead, handler called once.
def test_max_attempts_1_through_the_worker_dies_after_one_call(db_url):
    seed(db_url, max_attempts=1)
    calls = []

    def handler(conn, job):
        calls.append(job.attempts)
        raise RuntimeError("FAKE scorer failure")

    _drain(db_url, handler, Settings(database_url=db_url, retry_backoff_s=0, visibility_timeout_s=300))
    assert calls == [1]
    assert _jobs(db_url) == [("dead", 1, "RuntimeError: FAKE scorer failure")]


# Expected: a cap of zero or below is refused at enqueue (such a job could never be claimed or reaped, and
# would sit in the backlog that drives ingest saturation forever).
@pytest.mark.parametrize("cap", [0, -1])
def test_max_attempts_below_1_is_refused_at_enqueue(db_url, cap):
    with pytest.raises(psycopg.Error):
        seed(db_url, max_attempts=cap)
    assert _jobs(db_url) == []


# ---------------------------------------------------------------- ingest saturation: overshoot bound


# ADR-010 "Known limits": concurrent requests can overshoot max_pending_jobs by at most
# (concurrent requests x turns per trace x scorers). Expected: that bound holds; the measured overshoot is
# printed.
@pytest.mark.slow
def test_saturation_overshoot_stays_within_the_adr_010_bound(db_url):
    n, turns, cap = 16, 2, 4
    _, key = make_project(db_url, "adv", store_content=True)
    app = _app(db_url, pool_max=n + 2, scorers=("path_efficiency",), max_pending_jobs=cap)
    statuses = [None] * n
    barrier = threading.Barrier(n)
    auth = {"Authorization": f"Bearer {key}"}

    def go(i):
        body = {"trace_id": f"sat-{i}", "turns": [{"turn_index": t} for t in range(turns)]}
        with httpx.Client(timeout=60) as c:
            barrier.wait()
            statuses[i] = c.post(f"{base}/v1/traces", json=body, headers=auth).status_code

    with live_server(app) as base:
        threads = [threading.Thread(target=go, args=(i,)) for i in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(90)
    with psycopg.connect(db_url) as conn:
        jobs = conn.execute("SELECT count(*) FROM jobs").fetchone()[0]
    created = statuses.count(201)
    print(f"saturation: cap {cap}, {n} concurrent new traces x {turns} turns x 1 scorer -> "
          f"{created} x 201, {statuses.count(429)} x 429, {jobs} jobs, overshoot {jobs - cap}")  # fmt: skip
    assert set(statuses) <= {201, 429}, statuses
    assert jobs == created * turns
    assert jobs <= cap + n * turns * 1


# A single request is enough to overshoot: the check counts the backlog before the write, not after.
def test_one_large_trace_overshoots_by_its_own_jobs(db_url):
    _, key = make_project(db_url, "adv", store_content=True)
    with TestClient(_app(db_url, scorers=("path_efficiency",), max_pending_jobs=1)) as client:
        body = {"trace_id": "big", "turns": [{"turn_index": t} for t in range(200)]}
        r = client.post("/v1/traces", json=body, headers={"Authorization": f"Bearer {key}"})
    with psycopg.connect(db_url) as conn:
        jobs = conn.execute("SELECT count(*) FROM jobs").fetchone()[0]
    print(f"single request: cap 1 -> HTTP {r.status_code}, {jobs} jobs (overshoot {jobs - 1})")
    assert r.status_code == 201 and jobs == 200  # within ADR-010's bound (1 request x 200 turns x 1 scorer)


# ---------------------------------------------------------------- metadata-only project + LLM scorer enabled


# Contract 3.4 Q5 / section G: the existing metadata-only test checks stored content, not which jobs exist.
# Expected: a metadata-only project gets jobs for the programmatic scorers only, never for an LLM scorer.
@pytest.mark.parametrize(
    ("scorers", "expected"),
    [
        (("task_completion",), set()),
        (("task_completion", "groundedness", "tool_call_correctness", "path_efficiency"),
         {"tool_call_correctness", "path_efficiency"}),
    ],
    ids=["default-llm-only", "all-four"],
)  # fmt: skip
def test_metadata_only_project_never_gets_llm_jobs(db_url, scorers, expected):
    _, key = make_project(db_url, "adv-meta", store_content=False)
    with TestClient(_app(db_url, scorers=scorers)) as client:
        body = {"trace_id": "m", "turns": [{"turn_index": 0, "input": "FAKE q", "output": "FAKE a"}]}
        r = client.post("/v1/traces", json=body, headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 201
    with psycopg.connect(db_url) as conn:
        got = {row[0] for row in conn.execute("SELECT scorer FROM jobs").fetchall()}
    assert got == expected


# Contract 5.2: the content-needs map ingest uses must equal each scorer's own declaration.
def test_needs_content_map_matches_scorer_classes():
    classes = [TaskCompletionScorer, GroundednessScorer, ToolCallCorrectnessScorer, PathEfficiencyScorer]
    assert NEEDS_CONTENT == {c.name: c.needs_content for c in classes}


# ---------------------------------------------------------------- scores: -0.0 and int coercion


# Expected: -0.0 is normalised to +0.0 (the value is "in [0, 1]"; a stored or served "-0.0" is noise).
def test_negative_zero_is_normalised_in_score():
    v = Score(-0.0, "FAKE rationale", False).value
    assert math.copysign(1.0, v) == 1.0, f"Score(-0.0).value kept the sign: {v!r}"


def test_negative_zero_is_not_persisted(db_url):
    (turn,) = seed(db_url)
    with psycopg.connect(db_url) as conn:
        write_score(conn, turn, "path_efficiency", "adv-1", Score(-0.0, "FAKE rationale", False))
        stored, as_text = conn.execute("SELECT value, value::text FROM scores").fetchone()
    assert math.copysign(1.0, stored) == 1.0, f"stored value {stored!r} (text {as_text!r})"


# Expected: every bad value raises TypeError or ValueError (what callers catch), including an int too large to
# convert to float.
@pytest.mark.parametrize("value", [10**400, -(10**400)], ids=["huge", "-huge"])
def test_huge_int_raises_type_or_value_error(value):
    try:
        Score(value, "FAKE rationale", False)
    except (TypeError, ValueError):
        return
    except Exception as exc:  # noqa: BLE001 - the finding is which exception type escapes
        pytest.fail(f"Score(int of {len(str(value))} chars) raised {type(exc).__name__}: {exc}")
    pytest.fail("Score accepted an out-of-range int")


def test_ints_are_coerced_to_float():
    for v in (0, 1):
        s = Score(v, "FAKE rationale", False)
        assert type(s.value) is float and s.value == v


# ---------------------------------------------------------------- scores: details not JSON-serialisable


# Contract 5.2 / 5.4 Q2: details that cannot be stored fail only at persist, and the job is then retried,
# calling the scorer (a judge, for LLM scorers) again each time. Expected: like NotScorable, a deterministic
# failure is not retried: either Score refuses the details at construction, or the job is dead after ONE
# scorer call.
BAD_DETAILS = {
    "object": {"x": object()},
    "datetime": {"at": datetime(2026, 10, 3, tzinfo=UTC)},
    "nan": {"x": math.nan},
}


@pytest.mark.parametrize("kind", list(BAD_DETAILS))
def test_unstorable_details_are_not_retried_until_dead(db_url, kind):
    seed(db_url, max_attempts=3)
    calls = []
    try:
        Score(0.5, "FAKE rationale", False, BAD_DETAILS[kind])
    except (TypeError, ValueError):
        return  # refused at construction: the expected behaviour

    def handler(conn, job):
        calls.append(job.attempts)
        result = Score(0.5, "FAKE rationale", False, BAD_DETAILS[kind])
        return lambda c: write_score(c, job.turn_id, job.scorer, "adv-1", result)

    _drain(db_url, handler, Settings(database_url=db_url, retry_backoff_s=0, visibility_timeout_s=300))
    jobs = _jobs(db_url)
    with psycopg.connect(db_url) as conn:
        scores = conn.execute("SELECT count(*) FROM scores").fetchone()[0]
    assert calls == [1] and jobs[0][0] == "dead", (
        f"details={kind}: scorer called {len(calls)} times (attempts {calls}); job {jobs[0][:2]}; "
        f"last_error {str(jobs[0][2])[:160]!r}; scores written {scores}"
    )
