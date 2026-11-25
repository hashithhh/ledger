# Deployment layer results (vault 4.12-4.18), started 2026-11-22

Append-only: each run adds a section. Verdicts are DONE, FAILED, NOT RUN or UNVERIFIED, each with
its evidence. Integration branch `deploy/layer`, created from `perf-gate-build` `57203d6`; it merges
into `perf-gate-build` only after L8 ends (owner decision).

## Run 1, 2026-11-22: phase D1, observability in the service (4.16, 4.17 code)

Branch `deploy/observability` -> PR into `deploy/layer`.

| Task | Verdict | Evidence |
|---|---|---|
| 4.17 Prometheus metrics in API and worker | DONE in code (PR open, not yet merged); nothing scraped by a Prometheus server yet | `src/ledger/observability.py`, `src/ledger/api/app.py` (`/metrics`, middleware), `src/ledger/worker.py`; `tests/test_observability.py`; `docs/results/deploy/d1-metrics-sample-2026-11-22.txt` |
| 4.17 Grafana dashboard | DONE as a file; NOT RUN in a Grafana | `deploy/grafana/ledger-operational.json`; `tests/test_observability.py::test_dashboard_queries_only_operational_metrics` |
| 4.16 OpenTelemetry traces | DONE in code, off by default; NOT RUN against a collector | `src/ledger/observability.py` (`setup_tracing`, `instrument_app`, `job_span`); `tests/test_observability.py::test_nothing_from_otel_sdk_is_imported_or_installed_by_default` |

Metrics:

- `ledger_http_request_duration_seconds{method,route}` (histogram), `ledger_http_errors_total{method,route,status_class}`.
  `route` is the route template (`/v1/turns/{turn_id}`), `__unmatched__` for a path no route matches,
  and `__other__` beyond 64 templates; `method` is one of seven verbs or `OTHER`; `status_class` is
  `4xx`/`5xx`. `/metrics` itself is not counted.
- `ledger_ingest_duration_seconds{status_class}`: `POST /v1/traces`, recorded by app middleware;
  `src/ledger/api/ingest.py` is not edited. Requests the body bound rejects (411/413) count too.
- `ledger_queue_jobs{state}` for `queued|running|done|dead`, read at scrape time with one
  `SELECT state, count(*) FROM jobs GROUP BY state` in a `READ ONLY` transaction with
  `statement_timeout = 2000` ms. Database down: the gauge is absent, `ledger_queue_scrape_success 0`,
  `/metrics` answers 200 (sample file above).
- Worker (port `LEDGER_WORKER_METRICS_PORT`, default 9091, 0 disables):
  `ledger_worker_heartbeat_timestamp_seconds`, `ledger_worker_jobs_processed_total`,
  `ledger_worker_jobs_failed_total{reason=error|not_scorable|lease_lost}`,
  `ledger_worker_job_duration_seconds{outcome}`.
- No score or score-trend metric or panel (vault scope guard; asserted by tests).

Checks (`docs/results/deploy/d1-checks-2026-11-22.txt`): `ruff check .` and
`ruff format --check src tests migrations` pass; `pytest -q -m "not slow"` with a real PostgreSQL
16.2: 1613 passed, 7 deselected (the slow crash/load tests, not run). The PR's CI run is linked in the PR.

Gaps and notes:

- FastAPI 0.142 itself imports the OpenTelemetry API (`uv.lock`: `fastapi` depends on
  `opentelemetry-api`). "Off by default" is therefore tested as: no `opentelemetry.sdk`,
  `opentelemetry.exporter` or `opentelemetry.instrumentation` module loaded, the global tracer
  provider is the API's `ProxyTracerProvider`, and the worker tracer is `None`.
- No owner-module metric was needed; owner modules are untouched.
- The queue count is a full `GROUP BY` over `jobs`; on a very large table the 2 s timeout makes the
  gauge absent rather than slow the scrape. UNVERIFIED at production table sizes.
- `/metrics` is unauthenticated, like `/healthz`; it carries route templates and counts only.

Hardware: not relevant to D1 (no cluster). RAM gate: NOT RUN (phase D3).

## Run 2, 2026-11-25: D1 gaps closed (cloud session; owner's laptop not reachable)

Work done in a cloud dev container from a fresh clone, not in `~/projects/Ledger-deploy`; the L8
checkout on the laptop was not touched. Hardware for the numbers below: Intel Xeon @ 2.10GHz,
2 vCPU, 8 GiB RAM, PostgreSQL 16.15 (named in each evidence file).

| Gap from run 1 | Verdict | Evidence |
|---|---|---|
| Queue gauge scanned the whole `jobs` table | FIXED | Migration `0012_jobs_dead_index.py` adds `jobs_dead` (partial, `state = 'dead'`); `QUEUE_SQL` now counts `queued`, `running`, `dead` only, each an index-only scan. 2,000,000 jobs: old `GROUP BY` 144 ms, new query 0.8 ms (`docs/results/deploy/d1-queue-gauge-bench-2026-11-25.txt`). `done` is no longer exported; the dashboard never used it. Test: `tests/test_observability.py::test_queue_depth_counts_are_index_only_and_skip_done` |
| "FastAPI imports the OpenTelemetry API" was unverified | VERIFIED | `fastapi.telemetry` in FastAPI 0.142.0 imports `opentelemetry` (API 1.45.2); with the endpoint unset, `create_app()` loads no SDK, exporter or instrumentation module (`docs/results/deploy/d1-fastapi-otel-import-2026-11-25.txt`) |
| `/metrics` unauthenticated | FIXED (opt-in) | `LEDGER_METRICS_TOKEN` set -> `/metrics` needs `Authorization: Bearer <token>` (constant-time compare), else 401; unset = open for in-cluster scraping. The token is kept out of `Settings` repr. Tests: `test_metrics_token_when_set_is_required`, `test_metrics_token_is_not_in_settings_repr` |

Checks (this container): `ruff check .` and `ruff format --check src tests migrations` pass.
`pytest -q -m "not slow"` on PostgreSQL 16.15: 1615 passed, 1 failed, 7 deselected (290 s). The one
failure is `tests/test_perf_loop.py::test_real_block_buffered_child_is_diagnosed_not_scored`; it
fails 3/3 on the unchanged `deploy/layer` base in the same container and passes in CI, so it is this
container's pipe timing, not this change. `perf_loop.py` is an L8 runner file and was not edited.
