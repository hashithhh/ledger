"""Ledger's operational telemetry (vault 4.16, 4.17): /metrics, bounded labels, queue depth, worker
metrics, and OpenTelemetry off by default."""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families

from ledger import worker
from ledger.api.app import create_app
from ledger.config import Settings
from ledger.observability import (
    MAX_ROUTE_LABELS,
    OTHER_ROUTE,
    QUEUE_SQL,
    UNMATCHED_ROUTE,
    QueueDepthCollector,
    RouteLabels,
    WorkerMetrics,
    job_span,
    setup_tracing,
    tracing_enabled,
)
from ledger.queue import Job

DOWN = "postgresql://ledger:x@127.0.0.1:1/ledger"  # nothing listens on port 1
ROOT = Path(__file__).resolve().parents[1]


def families(text: str) -> dict:
    return {f.name: f for f in text_string_to_metric_families(text)}


def samples(text: str, name: str) -> list:
    return [s for f in text_string_to_metric_families(text) for s in f.samples if s.name == name]


@contextmanager
def client(url: str = DOWN, **settings):
    with TestClient(create_app(Settings(database_url=url, health_timeout_s=1.0, **settings))) as c:
        yield c


# --- /metrics ------------------------------------------------------------------------------------
def test_metrics_exposition_parses_and_is_operational_only():
    with client() as c:
        c.get("/healthz")
        r = c.get("/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    names = set(families(r.text))
    assert {
        "ledger_http_request_duration_seconds",
        "ledger_http_errors",
        "ledger_queue_scrape_success",
    } <= names
    assert not any("score" in n for n in names)  # vault: no score or score-trend metric


def test_route_label_is_the_template_and_metrics_is_not_counted():
    with client() as c:
        for _ in range(3):
            c.get(f"/v1/turns/{uuid.uuid4()}")
        c.get("/metrics")
        text = c.get("/metrics").text
    routes = {s.labels["route"] for s in samples(text, "ledger_http_request_duration_seconds_count")}
    assert "/v1/turns/{turn_id}" in routes
    assert not any(r.startswith("/v1/turns/") and r != "/v1/turns/{turn_id}" for r in routes)
    assert "/metrics" not in routes


def test_no_label_explosion_from_raw_or_unknown_paths():
    with client() as c:
        for i in range(300):
            c.get(f"/no/such/path/{i}/{uuid.uuid4()}")
            c.get(f"/v1/regressions/{uuid.uuid4()}")
        c.request("BREW", "/healthz")  # an unknown method folds into OTHER
        text = c.get("/metrics").text
    durations = samples(text, "ledger_http_request_duration_seconds_count")
    routes = {s.labels["route"] for s in durations}
    methods = {s.labels["method"] for s in durations}
    assert len(routes) <= MAX_ROUTE_LABELS + 2
    assert UNMATCHED_ROUTE in routes and "/v1/regressions/{case_id}" in routes
    assert methods <= {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "OTHER"}
    errors = samples(text, "ledger_http_errors_total")
    assert {s.labels["status_class"] for s in errors} <= {"4xx", "5xx"}


def test_route_label_cap_folds_into_other():
    labels = RouteLabels(cap=2)
    assert [labels(t) for t in ("/a", "/b", "/c", "/a", None)] == [
        "/a",
        "/b",
        OTHER_ROUTE,
        "/a",
        UNMATCHED_ROUTE,
    ]


def test_ingest_latency_is_recorded_without_touching_ingest():
    # A body over the bound is rejected (413) by app middleware before ingest runs; it still counts.
    with client(max_body_bytes=10) as c:
        c.post("/v1/traces", content=b"x" * 100, headers={"content-type": "application/json"})
        text = c.get("/metrics").text
    ingest = samples(text, "ledger_ingest_duration_seconds_count")
    assert [(s.labels["status_class"], s.value) for s in ingest] == [("4xx", 1.0)]
    errors = samples(text, "ledger_http_errors_total")
    assert any(s.labels["route"] == "/v1/traces" and s.labels["method"] == "POST" for s in errors)


# --- queue depth ---------------------------------------------------------------------------------
def test_queue_gauge_is_absent_and_metrics_stays_200_when_the_db_is_down():
    with client() as c:
        r = c.get("/metrics")
    assert r.status_code == 200
    assert samples(r.text, "ledger_queue_scrape_success")[0].value == 0.0
    assert samples(r.text, "ledger_queue_jobs") == []  # absent, never a fake zero


class _Recorder:
    """A stand-in connection pool that records every statement the collector sends."""

    def __init__(self):
        self.sql: list[str] = []

    @contextmanager
    def connection(self, timeout):
        yield self

    @contextmanager
    def transaction(self):
        self.sql.append("BEGIN")
        yield
        self.sql.append("COMMIT")

    def execute(self, statement):
        self.sql.append(statement)
        return self

    def fetchall(self):
        return [("queued", 3), ("dead", 1), ("unknown-state", 9)]


def test_queue_query_is_one_read_only_select_with_a_timeout():
    pool = _Recorder()
    counts = QueueDepthCollector(lambda: pool, 1.0).read()
    assert counts == {"queued": 3, "running": 0, "dead": 1}
    assert pool.sql[0] == "BEGIN" and pool.sql[1] == "SET TRANSACTION READ ONLY"
    assert pool.sql[2].startswith("SET LOCAL statement_timeout")
    assert pool.sql[3] == QUEUE_SQL and QUEUE_SQL.lstrip().upper().startswith("SELECT")
    assert pool.sql[-1] == "COMMIT"


def test_queue_depth_against_postgres_is_read_only(db_url, monkeypatch):
    with client(db_url) as c:
        text = c.get("/metrics").text
        collector = QueueDepthCollector(lambda: c.app.state.pool, 1.0)
        assert collector.read() == {"queued": 0, "running": 0, "dead": 0}
        # The collector's transaction is read-only: the same path with a write is refused, not run.
        monkeypatch.setattr("ledger.observability.QUEUE_SQL", "DELETE FROM jobs RETURNING state, 1")
        assert collector.read() is None
    assert samples(text, "ledger_queue_scrape_success")[0].value == 1.0
    by_state = {s.labels["state"]: s.value for s in samples(text, "ledger_queue_jobs")}
    assert by_state == {"queued": 0.0, "running": 0.0, "dead": 0.0}


def test_queue_depth_counts_are_index_only_and_skip_done(db_url):
    """Each exported state is counted through a partial index (0003, 0012, 0013), so the scrape cost
    does not grow with the unbounded `done` history; `done` itself is never exported."""
    assert "done" not in QUEUE_SQL
    with client(db_url) as c, c.app.state.pool.connection() as conn:
        conn.execute("SET enable_seqscan = off")  # make the planner reveal a missing index
        plan = "\n".join(r[0] for r in conn.execute(f"EXPLAIN {QUEUE_SQL}").fetchall())
    assert "Seq Scan" not in plan, plan
    # jobs_active holds queued and running jobs, so the planner may use it or jobs_leased for `running`.
    assert plan.count("Index Only Scan using") == 3, plan
    for index in ("jobs_active", "jobs_dead"):
        assert index in plan, plan


def test_metrics_token_when_set_is_required():
    token = "t0ken-" + uuid.uuid4().hex
    with client(metrics_token=token) as c:
        assert c.get("/metrics").status_code == 401
        assert c.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert c.get("/metrics", headers={"Authorization": token}).status_code == 401
        ok = c.get("/metrics", headers={"Authorization": f"Bearer {token}"})
        assert c.get("/healthz").status_code in (200, 503)  # other routes are unaffected
    assert ok.status_code == 200 and "ledger_http_request_duration_seconds" in ok.text


def test_metrics_token_is_not_in_settings_repr():
    token = "secret-" + uuid.uuid4().hex
    settings = Settings.from_env({"LEDGER_DATABASE_URL": DOWN, "LEDGER_METRICS_TOKEN": token})
    assert settings.metrics_token == token and token not in repr(settings)


# --- worker --------------------------------------------------------------------------------------
class _Conn:
    def transaction(self):
        return _NoTxn()


class _NoTxn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Pool:
    @contextmanager
    def connection(self):
        yield _Conn()


def _job():
    return Job(id=7, turn_id="t", scorer="task_completion", attempts=1, worker="w")


def test_worker_records_outcomes_duration_and_heartbeat(monkeypatch):
    metrics = WorkerMetrics()
    monkeypatch.setattr(worker, "METRICS", metrics)
    monkeypatch.setattr(worker, "reap", lambda conn, vt: 0)
    monkeypatch.setattr(worker, "claim", lambda conn, w, vt: _job())
    monkeypatch.setattr(worker, "complete", lambda conn, job: None)
    monkeypatch.setattr(worker, "fail", lambda conn, job, err, backoff: "queued")
    settings = Settings(database_url=DOWN)

    def boom(conn, job):
        raise RuntimeError("judge down")

    assert worker.run_once(_Pool(), lambda conn, job: None, "w", settings)
    assert worker.run_once(_Pool(), boom, "w", settings)
    worker.serve(_Pool(), None, "w", settings, should_stop=iter([False, True]).__next__, step=lambda *a: True)

    from prometheus_client import generate_latest

    text = generate_latest(metrics.registry).decode()
    assert samples(text, "ledger_worker_jobs_processed_total")[0].value == 1.0
    failed = {s.labels["reason"]: s.value for s in samples(text, "ledger_worker_jobs_failed_total")}
    assert failed == {"error": 1.0, "not_scorable": 0.0, "lease_lost": 0.0}
    durations = {
        s.labels["outcome"]: s.value for s in samples(text, "ledger_worker_job_duration_seconds_count")
    }
    assert durations == {"done": 1.0, "error": 1.0}
    assert samples(text, "ledger_worker_heartbeat_timestamp_seconds")[0].value > 0


def test_worker_metrics_port_zero_starts_nothing():
    from ledger.observability import serve_worker_metrics

    assert serve_worker_metrics(WorkerMetrics(), 0) is False


# --- OpenTelemetry -------------------------------------------------------------------------------
def test_tracing_is_off_without_an_endpoint():
    assert not tracing_enabled({})
    assert not tracing_enabled({"OTEL_EXPORTER_OTLP_ENDPOINT": "  "})
    assert setup_tracing("ledger-api", {}) is None
    with job_span(None, _job()):  # no tracer: a plain no-op context
        pass


def test_nothing_from_otel_sdk_is_imported_or_installed_by_default():
    # A fresh interpreter, so other tests' imports cannot hide a leak.
    code = """
import json, os, sys
os.environ.pop("OTEL_EXPORTER_OTLP_ENDPOINT", None)
from fastapi.testclient import TestClient
from ledger.api.app import create_app
from ledger.config import Settings
from ledger import worker
settings = Settings(database_url="postgresql://x:y@127.0.0.1:1/z", health_timeout_s=0.5)
with TestClient(create_app(settings)) as c:
    c.get("/healthz"); c.get("/metrics"); c.get("/v1/stats")
from opentelemetry import trace
loaded = sorted(m for m in sys.modules if m.startswith(("opentelemetry.sdk", "opentelemetry.exporter",
                                                        "opentelemetry.instrumentation")))
print(json.dumps({"loaded": loaded, "provider": type(trace.get_tracer_provider()).__name__,
                  "worker_tracer": worker._tracer}))
"""
    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("OTEL_")}
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        check=True,
        timeout=120,
    )
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result["loaded"] == []
    assert result["provider"] == "ProxyTracerProvider"  # the API default: records and exports nothing
    assert result["worker_tracer"] is None


def test_tracing_on_installs_a_provider_and_spans_jobs(monkeypatch):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    provider, exporter = TracerProvider(), InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test")
    with job_span(tracer, _job()):
        pass
    (span,) = exporter.get_finished_spans()
    assert span.name == "ledger.job"
    assert span.attributes["ledger.job.scorer"] == "task_completion"
    assert "turn" not in " ".join(span.attributes)  # job identity only; no ingested content


# --- dashboard -----------------------------------------------------------------------------------
def test_dashboard_queries_only_operational_metrics():
    board = json.loads((ROOT / "deploy" / "grafana" / "ledger-operational.json").read_text(encoding="utf-8"))
    exprs = [t["expr"] for p in board["panels"] for t in p.get("targets", [])]
    assert exprs
    allowed = ("ledger_http_", "ledger_ingest_", "ledger_queue_", "ledger_worker_", "up")
    for expr in exprs:
        assert "score" not in expr
        metrics = [
            w
            for w in expr.replace("(", " ").replace(")", " ").replace("{", " ").split()
            if w.startswith("ledger_")
        ]
        assert all(m.startswith(allowed) for m in metrics), expr
