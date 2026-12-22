"""Work per job must not grow with the finished history (ADR-023).

The plans are checked on a table where finished jobs outnumber active ones 1,000 to 1, which is
what a long-running install looks like.
"""

import re
import threading

import psycopg
import pytest
from conftest import make_project
from test_queue import seed_jobs

from ledger.config import Settings
from ledger.db import make_pool
from ledger.queue import CLAIM_SQL, backlog, claim
from ledger.worker import serve_all

HISTORY = 5000


def _finished_history(conn, project_id: int, n: int = HISTORY) -> None:
    conn.execute(
        "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) "
        "SELECT %s, 'old-' || g, sha256(g::text::bytea), 1 FROM generate_series(1, %s) g",
        (project_id, n),
    )
    conn.execute(
        "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored) "
        "SELECT encode(sha256(('old-' || g)::bytea), 'hex'), %s, 'old-' || g, 0, false "
        "FROM generate_series(1, %s) g",
        (project_id, n),
    )
    conn.execute(
        "INSERT INTO jobs (turn_id, scorer, state, attempts, max_attempts) "
        "SELECT encode(sha256(('old-' || g)::bytea), 'hex'), 'path_efficiency', 'done', 1, 5 "
        "FROM generate_series(1, %s) g",
        (n,),
    )


def _rows_filtered(plan: str) -> int:
    return sum(int(n) for n in re.findall(r"Rows Removed by Filter: (\d+)", plan))


def test_claim_and_backlog_do_not_read_finished_jobs(db_url):
    pid, _ = make_project(db_url, "history")
    with psycopg.connect(db_url, autocommit=True) as conn:
        _finished_history(conn, pid)
    ids = seed_jobs(db_url, 5)
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("ANALYZE jobs")
        explain = "EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF) "
        with conn.transaction(force_rollback=True):
            rows = conn.execute(explain + CLAIM_SQL, {"vt": 300.0, "worker": "w"}).fetchall()
        plan = "\n".join(r[0] for r in rows)
        assert "jobs_active" in plan and _rows_filtered(plan) == 0, plan
        count_active = "SELECT count(*) FROM jobs WHERE state IN ('queued', 'running')"
        rows = conn.execute(explain + count_active).fetchall()
        plan = "\n".join(r[0] for r in rows)
        assert "jobs_active" in plan and "Seq Scan" not in plan, plan
        assert backlog(conn) == 5
        assert claim(conn, "w", 300.0).turn_id == ids[0]


def test_an_expired_lease_is_still_reclaimed_before_younger_queued_jobs(db_url):
    ids = seed_jobs(db_url, 3)
    with psycopg.connect(db_url, autocommit=True) as conn:
        first = claim(conn, "dead-worker", 300.0)
        conn.execute("UPDATE jobs SET locked_at = now() - interval '1 hour' WHERE id = %s", (first.id,))
        again = claim(conn, "w", 300.0)
        assert (again.turn_id, again.attempts) == (ids[0], 2)
        assert claim(conn, "w", 300.0).turn_id == ids[1]


# --- worker_concurrency ----------------------------------------------------------------------------


def _drained(db_url: str) -> bool:
    with psycopg.connect(db_url) as conn:
        return backlog(conn) == 0


def test_one_process_scores_several_jobs_at_once_and_each_job_once(db_url):
    seed_jobs(db_url, 12)
    settings = Settings(database_url=db_url, worker_concurrency=4, poll_interval_s=0.01)
    together = threading.Barrier(4, timeout=20)  # passes only if four handlers are inside at once
    seen, lock = [], threading.Lock()

    def handler(conn, job):
        together.wait()
        with lock:
            seen.append((job.turn_id, job.worker))

    with make_pool(settings) as pool:
        pool.wait()
        serve_all(pool, handler, "host:1", settings, should_stop=lambda: _drained(db_url))
    assert len(seen) == 12 and len({turn for turn, _ in seen}) == 12
    assert {worker for _, worker in seen} == {f"host:1:{i}" for i in range(4)}
    with psycopg.connect(db_url) as conn:
        assert conn.execute("SELECT DISTINCT state, attempts FROM jobs").fetchall() == [("done", 1)]


def test_a_bug_in_one_thread_stops_the_process(db_url):
    settings = Settings(database_url=db_url, worker_concurrency=3, poll_interval_s=0.01)
    calls = threading.Semaphore(0)

    def step(pool, handler, worker_id, settings):
        calls.release()
        if worker_id.endswith(":1"):
            raise KeyError("bug")
        return False

    with pytest.raises(KeyError, match="bug"):
        serve_all(None, None, "host:1", settings, should_stop=lambda: False, step=step)


def test_concurrency_must_be_positive():
    settings = Settings(database_url="postgresql://unused", worker_concurrency=0)
    with pytest.raises(ValueError, match="LEDGER_WORKER_CONCURRENCY"):
        serve_all(None, None, "w", settings, should_stop=lambda: True)
