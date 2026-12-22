"""The scoring worker: claim one job, do the slow work outside any transaction, then write the
result and complete the job in one transaction (so a lost lease discards the write)."""

from __future__ import annotations

import logging
import os
import signal
import socket
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import psycopg
from psycopg_pool import ConnectionPool, PoolTimeout

from ledger.config import Settings
from ledger.db import make_pool
from ledger.observability import WorkerMetrics, job_span, serve_worker_metrics, setup_tracing
from ledger.queue import Job, LeaseLost, claim, complete, dead, fail, reap
from ledger.retention import BATCH, sweep
from ledger.scorers.base import NotScorable

log = logging.getLogger("ledger.worker")

# handler(conn, job) does the slow work (e.g. a judge call) and returns either None or a
# callable persist(conn) that is run inside the completing transaction.
Handler = Callable[[Any, Job], Callable[[Any], None] | None]

# Operational metrics (vault 4.17), served by main() on LEDGER_WORKER_METRICS_PORT. The tracer stays
# None (no spans, nothing imported) unless main() finds OTEL_EXPORTER_OTLP_ENDPOINT set (vault 4.16).
METRICS = WorkerMetrics()
_tracer = None


def run_once(pool: ConnectionPool, handler: Handler, worker_id: str, settings: Settings) -> bool:
    """Process at most one job. Returns False when there was nothing to claim."""
    with pool.connection() as conn:
        reap(conn, settings.visibility_timeout_s)
        job = claim(conn, worker_id, settings.visibility_timeout_s)
        if job is None:
            return False
        started, outcome = time.perf_counter(), "error"
        try:
            with job_span(_tracer, job):
                persist = handler(conn, job)
                with conn.transaction():
                    if persist is not None:
                        persist(conn)
                    complete(conn, job)
            outcome = "done"
        except LeaseLost:
            outcome = "lease_lost"
            log.warning("lease lost on job %s; result discarded", job.id)
        except NotScorable as exc:
            outcome = "not_scorable"
            # Retrying cannot help (e.g. content not stored): dead-letter now, reason kept.
            try:
                with conn.transaction():
                    dead(conn, job, f"NotScorable: {exc}")
            except LeaseLost:
                log.warning("lease lost on job %s while dead-lettering", job.id)
        except Exception as exc:  # noqa: BLE001 - any handler failure is a retryable job failure
            try:
                with conn.transaction():
                    state = fail(conn, job, f"{type(exc).__name__}: {exc}", settings.retry_backoff_s)
                log.warning("job %s failed (%s): %s", job.id, state, exc)
            except LeaseLost:
                log.warning("lease lost on job %s while recording failure", job.id)
        finally:
            METRICS.job(outcome, time.perf_counter() - started)
        return True


def serve(
    pool: ConnectionPool,
    handler: Handler,
    worker_id: str,
    settings: Settings,
    should_stop: Callable[[], bool],
    step: Callable[..., bool] = run_once,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Run `step` until asked to stop. A database outage (connection lost, pool exhausted) is waited
    out with capped exponential backoff instead of killing the worker; the job it was holding is
    re-claimed after its lease expires (ADR-011). Any other exception is a bug and propagates."""
    outage = 0
    while not should_stop():
        METRICS.beat()
        try:
            worked = step(pool, handler, worker_id, settings)
        except (psycopg.OperationalError, PoolTimeout) as exc:
            outage += 1
            delay = min(settings.poll_interval_s * 2**outage, settings.db_retry_max_s)
            log.warning(
                "database unavailable (%s: %s); retry %d in %.1fs", type(exc).__name__, exc, outage, delay
            )
            sleep(delay)
            continue
        if outage:
            log.info("database reachable again after %d failed attempt(s)", outage)
            outage = 0
        if not worked:
            sleep(settings.poll_interval_s)


def serve_all(
    pool: ConnectionPool,
    handler: Handler,
    worker_id: str,
    settings: Settings,
    should_stop: Callable[[], bool],
    **kwargs: Any,
) -> None:
    """Run `worker_concurrency` copies of `serve` in this process.

    Each copy claims under its own id, because the lease fence is (locked_by, attempts): two threads
    sharing an id could complete each other's job. A bug in one copy stops the others and is raised
    here, so the process still exits instead of quietly running with fewer workers.
    """
    n = settings.worker_concurrency
    if n < 1:
        raise ValueError(f"LEDGER_WORKER_CONCURRENCY must be at least 1, got {n}")
    if n == 1:
        serve(pool, handler, worker_id, settings, should_stop, **kwargs)
        return
    failures: list[BaseException] = []

    def body(name: str) -> None:
        try:
            serve(pool, handler, name, settings, lambda: bool(failures) or should_stop(), **kwargs)
        except BaseException as exc:  # noqa: BLE001 - re-raised in the main thread below
            failures.append(exc)

    threads = [
        threading.Thread(target=body, args=(f"{worker_id}:{i}",), name=f"scorer-{i}", daemon=True)
        for i in range(n)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if failures:
        raise failures[0]


def retention_loop(
    pool: ConnectionPool, settings: Settings, stop: threading.Event, batch: int = BATCH
) -> None:
    """Erase expired content every `retention_sweep_s`. Its own thread, so a slow judge cannot delay it.

    A failure is logged, shows in the last-success metric and is tried again: scoring goes on, and an
    operator can alert on content that is not being erased.
    """
    while not stop.is_set():
        try:
            erased = batch
            while erased == batch and not stop.is_set():
                with pool.connection() as conn:
                    erased = sweep(conn, batch)
                METRICS.erased(erased)
        except (psycopg.Error, PoolTimeout) as exc:
            log.warning("content retention sweep failed (%s: %s); trying again", type(exc).__name__, exc)
        except Exception:  # a bug here must not end the thread: scoring would go on and nothing be erased
            log.exception("content retention sweep failed; trying again")
        stop.wait(settings.retention_sweep_s)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=os.environ.get("LEDGER_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s"
    )
    settings = Settings.from_env()
    from ledger.scoring import build_handler  # scorers are wired in one place

    handler = build_handler(settings)
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    stop = False

    def _stop(signum, frame):  # noqa: ARG001
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    global _tracer
    _tracer = setup_tracing("ledger-worker")
    try:
        serve_worker_metrics(METRICS, settings.worker_metrics_port)
    except OSError as exc:  # metrics must never stop scoring
        log.warning("worker metrics port %s unavailable: %s", settings.worker_metrics_port, exc)
    # Each concurrent job holds one connection while it is scored, and the retention sweep needs one.
    pool = make_pool(replace(settings, pool_max=max(settings.pool_max, settings.worker_concurrency + 1)))
    pool.open(wait=True, timeout=60)
    log.info(
        "worker %s started; scorers=%s; concurrency=%d",
        worker_id,
        ",".join(settings.scorers),
        settings.worker_concurrency,
    )
    done = threading.Event()
    sweeper = threading.Thread(
        target=retention_loop, args=(pool, settings, done), name="retention", daemon=True
    )
    if settings.retention_sweep_s > 0:
        sweeper.start()
    try:
        serve_all(pool, handler, worker_id, settings, should_stop=lambda: stop)
    finally:
        done.set()
        if sweeper.is_alive():
            sweeper.join(10)
        pool.close()
    log.info("worker %s stopped", worker_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
