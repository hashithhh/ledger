"""REVIEW tests for queue.py (OWNER-REWRITE draft) and the worker/scoring path that uses it.

Added 2026-10-01 (overnight run 3, chunk C). A failing test is a FINDING; owner modules are not changed.
The seeding helper is copied (not imported) from the frozen tests/test_queue.py so these tests do not
depend on how the owner rewrites that file.
"""

import threading
import uuid

import psycopg
import pytest

from ledger.queue import LeaseLost, backlog, claim, complete, dead, enqueue, fail, reap

N_JOBS, N_CLAIMERS = 200, 8


def seed(db_url, n, scorer="path_efficiency", max_attempts=5):
    with psycopg.connect(db_url) as conn:
        pid = conn.execute(
            "INSERT INTO projects (name) VALUES ('rq') "
            "ON CONFLICT (name) DO UPDATE SET name = 'rq' RETURNING id"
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


def _expire_leases(db_url):
    with psycopg.connect(db_url) as conn:
        conn.execute("UPDATE jobs SET locked_at = now() - interval '1 hour' WHERE state = 'running'")


def _state(db_url):
    with psycopg.connect(db_url) as conn:
        return conn.execute("SELECT state, attempts, last_error FROM jobs").fetchall()


# Pins: SKIP LOCKED under contention: N claimers drain N_JOBS with every job claimed exactly once.
@pytest.mark.slow
def test_many_concurrent_claimers_claim_each_job_exactly_once(db_url):
    seed(db_url, N_JOBS)
    claimed: list[int] = []
    lock = threading.Lock()
    barrier = threading.Barrier(N_CLAIMERS)

    def worker(w):
        with psycopg.connect(db_url, autocommit=True) as conn:
            barrier.wait()
            while (job := claim(conn, f"w{w}", 300)) is not None:
                with lock:
                    claimed.append(job.id)
                complete(conn, job)

    threads = [threading.Thread(target=worker, args=(w,)) for w in range(N_CLAIMERS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    assert len(claimed) == N_JOBS and len(set(claimed)) == N_JOBS
    assert {s for s, _, _ in _state(db_url)} == {"done"}


# Pins: retry cap: max_attempts=2 -> queued after the first failure, dead after the second, error kept,
# never claimable again.
def test_retry_cap_then_dead_letter(db_url):
    seed(db_url, 1, max_attempts=2)
    with psycopg.connect(db_url, autocommit=True) as conn:
        j1 = claim(conn, "w", 300)
        assert fail(conn, j1, "FAKE boom 1", 0) == "queued"
        j2 = claim(conn, "w", 300)
        assert j2.attempts == 2
        assert fail(conn, j2, "FAKE boom 2", 0) == "dead"
        assert claim(conn, "w", 300) is None
    assert _state(db_url) == [("dead", 2, "FAKE boom 2")]


# Pins: max_attempts=1 dead-letters on the first failure.
def test_single_attempt_job_dies_on_first_failure(db_url):
    seed(db_url, 1, max_attempts=1)
    with psycopg.connect(db_url, autocommit=True) as conn:
        assert fail(conn, claim(conn, "w", 300), "FAKE", 0) == "dead"
        assert claim(conn, "w", 300) is None


# Pins: a worker "killed" mid-score (lease expires) is fenced: the job is re-claimed with attempts+1, the late
# complete/fail/dead from the old lease all raise LeaseLost, and the job ends done once.
def test_killed_worker_is_fenced_after_reclaim(db_url):
    seed(db_url, 1)
    with psycopg.connect(db_url, autocommit=True) as conn:
        stale = claim(conn, "victim", 300)
        _expire_leases(db_url)
        live = claim(conn, "replacement", 300)
        assert live.id == stale.id and live.attempts == stale.attempts + 1
        for late in (
            lambda: complete(conn, stale),
            lambda: fail(conn, stale, "x", 0),
            lambda: dead(conn, stale, "x"),
        ):
            with pytest.raises(LeaseLost):
                late()
        complete(conn, live)
    assert _state(db_url) == [("done", 2, None)]


# Pins: a lease that expires on the final attempt is counted in the backlog until reaped, then dead.
def test_final_attempt_zombie_counts_in_backlog_until_reaped(db_url):
    seed(db_url, 1, max_attempts=1)
    with psycopg.connect(db_url, autocommit=True) as conn:
        claim(conn, "victim", 300)
        _expire_leases(db_url)
        assert claim(conn, "other", 300) is None  # attempts == max: never re-claimed
        assert backlog(conn) == 1
        assert reap(conn, 300) == 1
        assert backlog(conn) == 0
    assert _state(db_url)[0][0] == "dead"


# Pins: duplicate turn ids inside one enqueue call make one job, no error.
def test_enqueue_deduplicates_within_one_call(db_url):
    (turn,) = seed(db_url, 1)
    with psycopg.connect(db_url, autocommit=True) as conn:
        assert enqueue(conn, [turn, turn], ["tool_call_correctness", "tool_call_correctness"], 5) == 1
        assert conn.execute("SELECT count(*) FROM jobs WHERE turn_id = %s", (turn,)).fetchone()[0] == 2


# Pins: double delivery of the same job through the real worker writes one score row (idempotent persist).
def test_double_delivery_writes_one_score(db_url):
    from ledger.config import Settings
    from ledger.db import make_pool
    from ledger.scoring import build_handler
    from ledger.worker import run_once

    seed(db_url, 1)
    s = Settings(database_url=db_url, scorers=("path_efficiency",), cold_start_min_samples=0)
    handler = build_handler(s)
    with make_pool(s) as pool:
        pool.wait()
        assert run_once(pool, handler, "w1", s)
        with psycopg.connect(db_url) as conn:  # redeliver: the job comes back as if its ack was lost
            conn.execute("UPDATE jobs SET state = 'queued', attempts = 0, locked_by = NULL, locked_at = NULL")
        assert run_once(pool, handler, "w2", s)
    with psycopg.connect(db_url) as conn:
        assert conn.execute("SELECT count(*) FROM scores").fetchone()[0] == 1
