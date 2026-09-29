"""ACCEPTANCE TESTS for the Postgres job queue (vault items 2.1/ADR-007, owner-owned claim query).

The owner rewrites the claim in src/ledger/queue.py until these pass. Jobs are claimed with
SELECT ... FOR UPDATE SKIP LOCKED; a claim is a lease (locked_by + attempts is the fencing token).
"""

import threading
import time
import uuid

import psycopg
import pytest

from ledger.queue import LeaseLost, claim, complete, enqueue


def seed_jobs(db_url, n, scorer="task_completion", visible_in_s=0):
    """n synthetic turns in one trace, one job each. Returns turn ids in enqueue order."""
    with psycopg.connect(db_url) as conn:
        pid = conn.execute(
            "INSERT INTO projects (name) VALUES ('q') "
            "ON CONFLICT (name) DO UPDATE SET name = 'q' RETURNING id"
        ).fetchone()[0]
        tid = f"trace-{uuid.uuid4().hex}"
        conn.execute(
            "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) VALUES (%s, %s, %s, %s)",
            (pid, tid, b"\x00" * 32, n),
        )
        ids = [uuid.uuid4().hex * 2 for _ in range(n)]
        for i, turn in enumerate(ids):
            conn.execute(
                "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored) "
                "VALUES (%s, %s, %s, %s, false)",
                (turn, pid, tid, i),
            )
        enqueue(conn, ids, [scorer], max_attempts=5)
        if visible_in_s:
            conn.execute("UPDATE jobs SET visible_at = now() + make_interval(secs => %s)", (visible_in_s,))
    return ids


def test_claim_returns_none_when_queue_is_empty(db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        assert claim(conn, "w1", visibility_timeout_s=60) is None


def test_claim_leases_one_job(db_url):
    ids = seed_jobs(db_url, 3)
    with psycopg.connect(db_url, autocommit=True) as conn:
        job = claim(conn, "w1", visibility_timeout_s=60)
        assert job is not None and job.turn_id == ids[0] and job.attempts == 1 and job.worker == "w1"
        state, locked_by = conn.execute(
            "SELECT state, locked_by FROM jobs WHERE id = %s", (job.id,)
        ).fetchone()
    assert (state, locked_by) == ("running", "w1")


def test_claim_is_fifo(db_url):
    ids = seed_jobs(db_url, 4)
    with psycopg.connect(db_url, autocommit=True) as conn:
        got = [claim(conn, "w1", visibility_timeout_s=60).turn_id for _ in range(4)]
    assert got == ids


def test_claim_skips_jobs_not_yet_visible(db_url):
    seed_jobs(db_url, 2, visible_in_s=3600)
    with psycopg.connect(db_url, autocommit=True) as conn:
        assert claim(conn, "w1", visibility_timeout_s=60) is None


def test_claim_skips_a_row_locked_by_another_transaction(db_url):
    ids = seed_jobs(db_url, 2)
    with psycopg.connect(db_url) as holder, psycopg.connect(db_url, autocommit=True) as conn:
        holder.execute(
            "SELECT id FROM jobs WHERE turn_id = %s FOR UPDATE", (ids[0],)
        )  # lock held, not committed
        t0 = time.monotonic()
        job = claim(conn, "w2", visibility_timeout_s=60)
        assert time.monotonic() - t0 < 2.0  # did not block on the locked row
        assert job is not None and job.turn_id == ids[1]


def test_complete_requires_the_lease(db_url):
    seed_jobs(db_url, 1)
    with psycopg.connect(db_url, autocommit=True) as conn:
        job = claim(conn, "w1", visibility_timeout_s=60)
        forged = job.__class__(job.id, job.turn_id, job.scorer, job.attempts, "someone-else")
        with pytest.raises(LeaseLost):
            complete(conn, forged)
        complete(conn, job)
        assert conn.execute("SELECT state FROM jobs WHERE id = %s", (job.id,)).fetchone()[0] == "done"
        with pytest.raises(LeaseLost):
            complete(conn, job)  # already done: no second completion


def test_concurrent_claimers_never_share_a_job(db_url):
    seed_jobs(db_url, 300)
    claimed: list[int] = []
    lock = threading.Lock()

    def worker(name):
        with psycopg.connect(db_url, autocommit=True) as conn:
            while (job := claim(conn, name, visibility_timeout_s=60)) is not None:
                complete(conn, job)
                with lock:
                    claimed.append(job.id)

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert len(claimed) == 300 and len(set(claimed)) == 300
    with psycopg.connect(db_url) as conn:
        assert conn.execute("SELECT count(*) FROM jobs WHERE state <> 'done'").fetchone()[0] == 0


def test_enqueue_is_idempotent(db_url):
    ids = seed_jobs(db_url, 2)
    with psycopg.connect(db_url) as conn:
        assert enqueue(conn, ids, ["task_completion"], max_attempts=5) == 0
        assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 2
