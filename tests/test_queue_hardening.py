"""Queue hardening (vault 2.1, ADR-011): visibility timeout, capped retries, dead-letter, fencing of
stale workers, idempotent score writes. Exercises the FROZEN queue (src/ledger/queue.py, owner rewrite)
without changing it; a failure here is recorded as BLOCKED with the exact change needed."""

import psycopg
import pytest
from test_queue import seed_jobs

from ledger.config import Settings
from ledger.db import make_pool
from ledger.queue import LeaseLost, claim, complete, dead, fail, reap
from ledger.scorers.base import NotScorable, Score
from ledger.scoring import write_score
from ledger.worker import run_once

VT = 300.0


def _expire_leases(db_url):
    with psycopg.connect(db_url) as conn:
        conn.execute("UPDATE jobs SET locked_at = now() - interval '1 hour' WHERE state = 'running'")


def _make_visible(db_url):
    with psycopg.connect(db_url) as conn:
        conn.execute("UPDATE jobs SET visible_at = now() WHERE state = 'queued'")


def _job_row(db_url):
    with psycopg.connect(db_url) as conn:
        return conn.execute("SELECT state, attempts, locked_by, last_error FROM jobs").fetchone()


def _scores(db_url):
    with psycopg.connect(db_url) as conn:
        return conn.execute("SELECT scorer, value FROM scores").fetchall()


def _score():
    return Score(0.4, "FAKE rationale", False, {})


def test_an_expired_lease_is_reclaimed_and_the_stale_worker_is_fenced(db_url):
    seed_jobs(db_url, 1)
    with psycopg.connect(db_url, autocommit=True) as conn:
        stale = claim(conn, "worker-a", VT)
        assert claim(conn, "worker-b", VT) is None  # lease still valid
        _expire_leases(db_url)
        fresh = claim(conn, "worker-b", VT)
        assert (fresh.id, fresh.attempts, fresh.worker) == (stale.id, 2, "worker-b")
        for late_write in (lambda: complete(conn, stale), lambda: fail(conn, stale, "x", 5.0),
                           lambda: dead(conn, stale, "x")):  # fmt: skip
            with pytest.raises(LeaseLost):
                late_write()
        complete(conn, fresh)
    assert _job_row(db_url)[:3] == ("done", 2, None)


def test_retries_are_capped_then_dead_lettered_with_the_error_kept(db_url):
    seed_jobs(db_url, 1)
    settings = Settings(database_url=db_url, max_attempts=5, retry_backoff_s=5.0)

    def always_fails(conn, job):
        raise RuntimeError(f"FAKE judge 503 on attempt {job.attempts}")

    with make_pool(settings) as pool:
        pool.wait()
        for _ in range(5):
            assert run_once(pool, always_fails, "w", settings) is True
            _make_visible(db_url)
        assert run_once(pool, always_fails, "w", settings) is False  # dead jobs are never claimed
    state, attempts, locked_by, last_error = _job_row(db_url)
    assert (state, attempts, locked_by) == ("dead", 5, None)
    assert "attempt 5" in last_error


def test_backoff_doubles_from_the_base(db_url):
    seed_jobs(db_url, 1)
    delays = []
    with psycopg.connect(db_url, autocommit=True) as conn:
        for _ in range(4):
            job = claim(conn, "w", VT)
            fail(conn, job, "FAKE", 5.0)
            delays.append(
                conn.execute("SELECT extract(epoch FROM visible_at - updated_at) FROM jobs").fetchone()[0]
            )
            conn.execute("UPDATE jobs SET visible_at = now()")
    assert [round(float(d)) for d in delays] == [5, 10, 20, 40]


def test_a_lease_expiring_on_the_final_attempt_is_reaped_to_dead(db_url):
    seed_jobs(db_url, 1)
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("UPDATE jobs SET attempts = max_attempts - 1")
        job = claim(conn, "crashed-worker", VT)
        assert job.attempts == 5
        assert reap(conn, VT) == 0  # lease still valid
        _expire_leases(db_url)
        assert claim(conn, "w2", VT) is None  # final attempt used: not claimable
        assert reap(conn, VT) == 1
    state, attempts, _, last_error = _job_row(db_url)
    assert (state, attempts) == ("dead", 5) and "lease expired on final attempt" in last_error


def test_not_scorable_dead_letters_immediately(db_url):
    seed_jobs(db_url, 1)
    settings = Settings(database_url=db_url)

    def not_scorable(conn, job):
        raise NotScorable("FAKE: content not stored")

    with make_pool(settings) as pool:
        pool.wait()
        run_once(pool, not_scorable, "w", settings)
    state, attempts, _, last_error = _job_row(db_url)
    assert (state, attempts) == ("dead", 1) and last_error.startswith("NotScorable: FAKE")


def test_a_stale_worker_racing_a_reclaim_cannot_double_score(db_url):
    (turn,) = seed_jobs(db_url, 1)
    with psycopg.connect(db_url, autocommit=True) as a, psycopg.connect(db_url, autocommit=True) as b:
        stale = claim(a, "worker-a", VT)
        _expire_leases(db_url)
        fresh = claim(b, "worker-b", VT)
        with b.transaction():
            write_score(b, turn, "task_completion", "llm-task_completion/v1", _score())
            complete(b, fresh)
        with pytest.raises(LeaseLost), a.transaction():  # the stale result rolls back with the lease check
            write_score(
                a, turn, "task_completion", "llm-task_completion/v1", Score(0.9, "FAKE stale", False, {})
            )
            complete(a, stale)
    assert _scores(db_url) == [("task_completion", 0.4)]


def test_score_writes_are_idempotent_on_turn_scorer_version(db_url):
    (turn,) = seed_jobs(db_url, 1)
    with psycopg.connect(db_url, autocommit=True) as conn:
        write_score(conn, turn, "task_completion", "llm-task_completion/v1", _score())
        write_score(
            conn, turn, "task_completion", "llm-task_completion/v1", Score(0.9, "FAKE again", False, {})
        )
        write_score(conn, turn, "task_completion", "llm-task_completion/v2", Score(0.7, "FAKE v2", False, {}))
    assert sorted(_scores(db_url)) == [("task_completion", 0.4), ("task_completion", 0.7)]


def test_a_failing_persist_leaves_no_partial_score_and_retries(db_url):
    (turn,) = seed_jobs(db_url, 1)
    settings = Settings(database_url=db_url)

    def handler(conn, job):
        def persist(c):
            write_score(c, turn, "task_completion", "llm-task_completion/v1", _score())
            raise RuntimeError("FAKE crash after the score write, before complete")

        return persist

    with make_pool(settings) as pool:
        pool.wait()
        run_once(pool, handler, "w", settings)
    assert _scores(db_url) == []
    state, attempts, _, last_error = _job_row(db_url)
    assert (state, attempts) == ("queued", 1) and "FAKE crash" in last_error
