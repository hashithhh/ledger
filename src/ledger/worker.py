"""The scoring worker: claim one job, do the slow work outside any transaction, then write the
result and complete the job in one transaction (so a lost lease discards the write)."""

from __future__ import annotations

import logging
import os
import signal
import socket
import sys
import time
from collections.abc import Callable
from typing import Any

import psycopg
from psycopg_pool import ConnectionPool, PoolTimeout

from ledger.config import Settings
from ledger.db import make_pool
from ledger.observability import WorkerMetrics, job_span, serve_worker_metrics, setup_tracing
from ledger.queue import Job, LeaseLost, claim, complete, dead, fail, reap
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
    pool = make_pool(settings)
    pool.open(wait=True, timeout=60)
    log.info("worker %s started; scorers=%s", worker_id, ",".join(settings.scorers))
    try:
        serve(pool, handler, worker_id, settings, should_stop=lambda: stop)
    finally:
        pool.close()
    log.info("worker %s stopped", worker_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
