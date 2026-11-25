# Pre-registration: O3, Ledger's OpenTelemetry traces against a real collector (vault 4.16)

Committed before the run. One run; the result is reported against these criteria unchanged.

Setup: kind cluster `ledger` on the owner's laptop, namespace `ledger-otel` (removed afterwards).
Collector: Jaeger all-in-one `jaegertracing/jaeger:2.23.0` pinned by index digest
`sha256:3823829974ccfc2485d2e48b165579091f32295022ae80ca49704e2f4834116e` (release v2.23.0, published
2026-11-05, https://github.com/jaegertracing/jaeger/releases/tag/v2.23.0; `docker manifest inspect`
shows linux/amd64), in-memory storage, `JAEGER_LISTEN_HOST=0.0.0.0` (its built-in config,
`cmd/jaeger/internal/all-in-one.yaml` at v2.23.0, binds OTLP 4318 and the query port to localhost
otherwise). Ledger chart from this commit's checkout, image built locally and `kind load`ed, with
`extraEnv OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger.ledger-otel.svc:4318`.

Traffic: one project and key from `ledger-entrypoint admin` (key masked); 5 SYNTHETIC traces of 2
turns from the existing harness `python -m ledger.bench.load --total 5 --concurrency 1 --turns 2`,
run inside the API pod, which waits until the worker has drained the scoring jobs. The API's
readiness probe requests `/healthz` every 5 s and Prometheus scrapes `/metrics` every 30 s
throughout, so both excluded paths receive traffic. Then the Jaeger query API (port-forward) is read
after a 15 s wait for the batch span processors, polling `/api/services` for at most 120 s.

PASS only if all four hold (script: `scripts/k8s/otel-collector.sh`, committed with this file):

1. `/api/services` lists both `ledger-api` and `ledger-worker`.
2. At least one span of service `ledger-api` with operation name `POST /v1/traces`.
3. At least one span of service `ledger-worker` named `ledger.job` with tag `ledger.job.scorer` set.
4. No operation of `ledger-api` (from `/api/services/ledger-api/operations`) and no span read
   names `healthz` or `metrics`.

FAIL if any does not hold. NOT RUN if MemAvailable < 3 GiB before the install.
