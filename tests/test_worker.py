"""Worker loop: claims one job at a time, hands it to a handler, completes or fails it."""

import psycopg
from test_queue import seed_jobs

from ledger.config import Settings
from ledger.db import make_pool
from ledger.worker import run_once


def _pool(db_url):
    pool = make_pool(Settings(database_url=db_url))
    pool.open(wait=True)
    return pool


def test_run_once_returns_false_when_idle(db_url):
    with _pool(db_url) as pool:
        assert (
            run_once(
                pool, handler=lambda conn, job: None, worker_id="w", settings=Settings(database_url=db_url)
            )
            is False
        )


def test_run_once_processes_one_job(db_url):
    ids = seed_jobs(db_url, 2)
    seen = []
    with _pool(db_url) as pool:
        processed = run_once(
            pool,
            handler=lambda conn, job: seen.append(job.turn_id),
            worker_id="w",
            settings=Settings(database_url=db_url),
        )
    assert processed is True and seen == [ids[0]]
    with psycopg.connect(db_url) as conn:
        states = dict(conn.execute("SELECT turn_id, state FROM jobs").fetchall())
    assert states == {ids[0]: "done", ids[1]: "queued"}


def test_handler_error_requeues_with_backoff(db_url):
    ids = seed_jobs(db_url, 1)

    def boom(conn, job):
        raise RuntimeError("judge unreachable")

    settings = Settings(database_url=db_url, retry_backoff_s=60.0)
    with _pool(db_url) as pool:
        assert run_once(pool, handler=boom, worker_id="w", settings=settings) is True
    with psycopg.connect(db_url) as conn:
        state, attempts, err, delay = conn.execute(
            "SELECT state, attempts, last_error, extract(epoch FROM visible_at - now()) "
            "FROM jobs WHERE turn_id = %s",
            (ids[0],),
        ).fetchone()
    assert (state, attempts) == ("queued", 1) and "judge unreachable" in err and delay > 30
