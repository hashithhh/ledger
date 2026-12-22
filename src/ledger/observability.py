"""Ledger's own operational telemetry (vault 4.16, 4.17): Prometheus metrics and opt-in OpenTelemetry traces.

Operational only: request latency and errors, ingest latency, queue depth, worker health. No score
or score-trend value is ever exported here.

Prometheus
- API: `GET /metrics` serves a per-app registry. HTTP metrics are labelled by route *template*
  (`/v1/turns/{turn_id}`), never by raw path, and every label has a fixed, capped value set.
- Queue depth (queued, running, dead) is read at scrape time with one read-only `SELECT` against
  `jobs`, bounded by a statement timeout. Each count is an index-only scan on a partial index
  (0003, 0012, 0013), so the cost does not grow with the unbounded `done` history; `done` is not
  exported (throughput is the worker's `ledger_worker_jobs_processed_total`). If the database is
  down the gauge is absent, `ledger_queue_scrape_success` is 0 and `/metrics` still answers 200.
- `/metrics` is open by default (in-cluster scraping). Set `LEDGER_METRICS_TOKEN` to require
  `Authorization: Bearer <token>`; Prometheus sends it with `authorization.credentials_file`.
- Worker: a registry in `ledger.worker`, served on its own port (`LEDGER_WORKER_METRICS_PORT`).

OpenTelemetry
- Off unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set. While it is unset Ledger imports none of the
  OpenTelemetry SDK, exporter or instrumentation packages and installs no tracer provider, so no
  span is recorded or exported. (FastAPI 0.142's `fastapi.telemetry` imports the OpenTelemetry
  *API* when it is installed; that API is a no-op without a provider. Verified in
  docs/results/deploy/d1-fastapi-otel-import-2026-11-25.txt.)
- These spans describe Ledger's own requests and jobs (service names `ledger-api`,
  `ledger-worker`). They are separate from the GenAI agent spans Ledger ingests as data (vault 1.6),
  which never pass through this tracer.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager, nullcontext
from typing import Any

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

# --- label hygiene -------------------------------------------------------------------------------
MAX_ROUTE_LABELS = 64  # distinct route-template label values per process; more fold into OTHER_ROUTE
OTHER_ROUTE = "__other__"
UNMATCHED_ROUTE = "__unmatched__"  # a 404 for a path no route matches: never the raw path
METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
INGEST_ROUTE = ("POST", "/v1/traces")
# Exported states: the live queue plus the dead letters. `done` grows without bound and has no
# partial index, so it is never counted at scrape time (see the module docstring).
JOB_STATES = ("queued", "running", "dead")  # migrations/versions/0003_jobs.py
QUEUE_SQL = (
    "SELECT 'queued', count(*) FROM jobs WHERE state = 'queued'"
    " UNION ALL SELECT 'running', count(*) FROM jobs WHERE state = 'running'"
    " UNION ALL SELECT 'dead', count(*) FROM jobs WHERE state = 'dead'"
)
QUEUE_TIMEOUT_MS = 2000  # statement timeout for the scrape-time query
EXCLUDED_PATHS = frozenset({"/metrics"})  # the scrape itself is not an operational request

LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
JOB_BUCKETS = (0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0)


def status_class(status: int) -> str:
    return f"{status // 100}xx" if 100 <= status < 600 else "other"


class RouteLabels:
    """Maps a request to a bounded route label: its template, capped at MAX_ROUTE_LABELS values."""

    def __init__(self, cap: int = MAX_ROUTE_LABELS):
        self.cap = cap
        self.seen: set[str] = set()

    def __call__(self, template: str | None) -> str:
        if not isinstance(template, str) or not template:
            return UNMATCHED_ROUTE
        if template in self.seen:
            return template
        if len(self.seen) >= self.cap:
            return OTHER_ROUTE
        self.seen.add(template)
        return template


def route_template(routes, scope: dict[str, Any]) -> str | None:
    """The template of the first route that fully matches `scope` (never the raw path).

    Used only for requests answered before routing (e.g. the body bound's 411/413); routed
    requests use the template FastAPI records in `scope["route"]`. Included routers are searched
    through their `original_router`.
    """
    from starlette.routing import Match

    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            found = route_template(inner.routes, scope)
            if found is not None:
                return found
            continue
        match, _ = route.matches(scope)
        if match == Match.FULL:
            return getattr(route, "path", None)
    return None


def method_label(method: str) -> str:
    return method if method in METHODS else "OTHER"


# --- API -----------------------------------------------------------------------------------------
class QueueDepthCollector(Collector):
    """Queue depth by state, read at scrape time. Read-only transaction, bounded statement timeout."""

    def __init__(self, pool_getter, timeout_s: float):
        self.pool_getter, self.timeout_s = pool_getter, timeout_s

    def read(self) -> dict[str, int] | None:
        pool = self.pool_getter()
        if pool is None:
            return None
        try:
            with pool.connection(timeout=self.timeout_s) as conn, conn.transaction():
                conn.execute("SET TRANSACTION READ ONLY")
                conn.execute(f"SET LOCAL statement_timeout = {QUEUE_TIMEOUT_MS}")
                rows = conn.execute(QUEUE_SQL).fetchall()
        except Exception:  # noqa: BLE001 - any failure means "no fresh value", never a failed scrape
            return None
        counts = dict.fromkeys(JOB_STATES, 0)
        for state, count in rows:
            if state in counts:
                counts[state] = int(count)
        return counts

    def collect(self) -> Iterator[GaugeMetricFamily]:
        counts = self.read()
        success = GaugeMetricFamily(
            "ledger_queue_scrape_success", "1 if the last scrape-time queue read succeeded, else 0"
        )
        success.add_metric([], 0 if counts is None else 1)
        yield success
        if counts is None:
            return  # absent, not zero: a dashboard must not read an outage as an empty queue
        depth = GaugeMetricFamily("ledger_queue_jobs", "Jobs in the queue table by state", labels=["state"])
        for state in JOB_STATES:
            depth.add_metric([state], counts[state])
        yield depth

    def describe(self):
        return []  # collected lazily; nothing to register up front


class ApiMetrics:
    """Per-app registry: building many apps (tests) never collides on a global registry."""

    def __init__(self, pool_getter, timeout_s: float = 2.0):
        self.registry = CollectorRegistry()
        self.routes = RouteLabels()
        self.request_seconds = Histogram(
            "ledger_http_request_duration_seconds",
            "HTTP request latency by route template",
            ["method", "route"],
            buckets=LATENCY_BUCKETS,
            registry=self.registry,
        )
        self.errors = Counter(
            "ledger_http_errors_total",
            "HTTP responses with status >= 400, by route template and status class",
            ["method", "route", "status_class"],
            registry=self.registry,
        )
        self.ingest_seconds = Histogram(
            "ledger_ingest_duration_seconds",
            "Latency of POST /v1/traces, by status class",
            ["status_class"],
            buckets=LATENCY_BUCKETS,
            registry=self.registry,
        )
        self.registry.register(QueueDepthCollector(pool_getter, timeout_s))

    def observe(self, template: str | None, method: str, status: int, seconds: float) -> None:
        route, method = self.routes(template), method_label(method)
        self.request_seconds.labels(method, route).observe(seconds)
        if status >= 400:
            self.errors.labels(method, route, status_class(status)).inc()
        if (method, route) == INGEST_ROUTE:
            self.ingest_seconds.labels(status_class(status)).observe(seconds)


# --- worker --------------------------------------------------------------------------------------
class WorkerMetrics:
    OUTCOMES = ("done", "error", "not_scorable", "lease_lost")

    def __init__(self):
        self.registry = CollectorRegistry()
        self.heartbeat = Gauge(
            "ledger_worker_heartbeat_timestamp_seconds",
            "Unix time of the worker loop's last iteration",
            registry=self.registry,
        )
        self.processed = Counter(
            "ledger_worker_jobs_processed_total", "Jobs completed successfully", registry=self.registry
        )
        self.failed = Counter(
            "ledger_worker_jobs_failed_total",
            "Jobs that did not complete, by reason",
            ["reason"],
            registry=self.registry,
        )
        self.duration = Histogram(
            "ledger_worker_job_duration_seconds",
            "Job processing time from claim to outcome, by outcome",
            ["outcome"],
            buckets=JOB_BUCKETS,
            registry=self.registry,
        )
        self.turns_erased = Counter(
            "ledger_worker_turns_erased_total",
            "Turns whose stored content was erased by the retention sweep",
            registry=self.registry,
        )
        self.retention_ok = Gauge(
            "ledger_worker_retention_last_success_timestamp_seconds",
            "Unix time of the last retention sweep that finished; alert when it stops moving",
            registry=self.registry,
        )
        for reason in self.OUTCOMES[1:]:
            self.failed.labels(reason)  # export zeros so rate() works from the first scrape

    def beat(self) -> None:
        self.heartbeat.set(time.time())

    def erased(self, turns: int) -> None:
        self.turns_erased.inc(turns)
        self.retention_ok.set(time.time())

    def job(self, outcome: str, seconds: float) -> None:
        if outcome not in self.OUTCOMES:
            outcome = "error"
        self.duration.labels(outcome).observe(seconds)
        if outcome == "done":
            self.processed.inc()
        else:
            self.failed.labels(outcome).inc()


def serve_worker_metrics(metrics: WorkerMetrics, port: int) -> bool:
    """Serve the worker registry on `port` (0 disables). Returns whether a server started."""
    if port <= 0:
        return False
    from prometheus_client import start_http_server

    addr = os.environ.get("LEDGER_WORKER_METRICS_ADDR", "0.0.0.0")  # noqa: S104 - container interface
    start_http_server(port, addr=addr, registry=metrics.registry)
    return True


# --- OpenTelemetry (opt-in) ----------------------------------------------------------------------
def tracing_enabled(env=None) -> bool:
    env = os.environ if env is None else env
    return bool(env.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip())


def setup_tracing(service_name: str, env=None):
    """Install an OTLP/HTTP tracer provider and return a tracer, or None when tracing is off.

    Nothing from the OpenTelemetry SDK, exporter or instrumentation is imported unless
    OTEL_EXPORTER_OTLP_ENDPOINT is set.
    """
    if not tracing_enabled(env):
        return None
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import SERVICE_NAME, Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    env = os.environ if env is None else env
    provider = TracerProvider(
        resource=Resource.create({SERVICE_NAME: env.get("OTEL_SERVICE_NAME") or service_name})
    )
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    return trace.get_tracer("ledger")


def instrument_app(app, env=None) -> bool:
    """FastAPI request spans for Ledger's API, only when tracing is on."""
    if setup_tracing("ledger-api", env) is None:
        return False
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,metrics")
    return True


def job_span(tracer, job) -> AbstractContextManager:
    """A span around one worker job, or a no-op context when tracing is off."""
    if tracer is None:
        return nullcontext()
    return tracer.start_as_current_span(
        "ledger.job",
        attributes={
            "ledger.job.id": int(job.id),
            "ledger.job.scorer": job.scorer,
            "ledger.job.attempt": job.attempts,
        },
    )
