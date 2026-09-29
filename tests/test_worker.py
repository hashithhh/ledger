"""Worker loop: claims one job at a time, hands it to a handler, completes or fails it."""

import psycopg
import pytest
from psycopg_pool import PoolTimeout
from test_queue import seed_jobs

from ledger.config import Settings
from ledger.db import make_pool
from ledger.worker import run_once, serve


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


# --- serve(): the long-running loop must outlive a database outage (found by the S1.8 compose smoke:
# `docker compose stop db` killed the worker with AdminShutdown, exit 1).


def _scripted_step(outcomes):
    """A stand-in for run_once that replays `outcomes`: an exception is raised, a bool returned."""
    it = iter(outcomes)
    calls = []

    def step(pool, handler, worker_id, settings):
        calls.append(worker_id)
        outcome = next(it)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    return step, calls


def test_serve_backs_off_and_continues_through_a_database_outage():
    step, calls = _scripted_step(
        [psycopg.errors.AdminShutdown("terminating connection"), PoolTimeout("no connection"), True, False]
    )
    sleeps = []
    settings = Settings(database_url="postgresql://unused", poll_interval_s=1.0, db_retry_max_s=30.0)
    serve(None, None, "w", settings, should_stop=lambda: len(calls) >= 4, step=step, sleep=sleeps.append)
    assert len(calls) == 4
    # outage: 1*2^1, 1*2^2; recovered: a processed job does not sleep; idle: one poll interval
    assert sleeps == [2.0, 4.0, 1.0]


def test_serve_outage_backoff_is_capped():
    step, calls = _scripted_step([psycopg.OperationalError("connection refused")] * 8)
    sleeps = []
    settings = Settings(database_url="postgresql://unused", poll_interval_s=1.0, db_retry_max_s=10.0)
    serve(None, None, "w", settings, should_stop=lambda: len(calls) >= 8, step=step, sleep=sleeps.append)
    assert sleeps == [2.0, 4.0, 8.0, 10.0, 10.0, 10.0, 10.0, 10.0]


def test_serve_backoff_resets_after_recovery():
    err = psycopg.OperationalError("connection refused")
    step, calls = _scripted_step([err, err, True, err])
    sleeps = []
    settings = Settings(database_url="postgresql://unused", poll_interval_s=1.0, db_retry_max_s=30.0)
    serve(None, None, "w", settings, should_stop=lambda: len(calls) >= 4, step=step, sleep=sleeps.append)
    assert sleeps == [2.0, 4.0, 2.0]


def test_serve_does_not_swallow_non_database_errors():
    step, _ = _scripted_step([ValueError("a bug in the loop")])
    settings = Settings(database_url="postgresql://unused")
    with pytest.raises(ValueError, match="a bug in the loop"):
        serve(None, None, "w", settings, should_stop=lambda: False, step=step, sleep=lambda s: None)


def test_serve_returns_immediately_when_asked_to_stop():
    step, calls = _scripted_step([])
    serve(None, None, "w", Settings(database_url="postgresql://unused"), should_stop=lambda: True, step=step)
    assert calls == []
