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

## Run 1 result (reported unchanged) and run 2 (pre-registered here, before it runs)

Run 1, `docs/results/deploy/d1-otel-collector-20261125T211543Z.txt` (+ `.json`): FAIL against the
criteria above. Criteria 1-3: no. Every Jaeger query returned "404 page not found" (raw responses in
the .json), because Jaeger v2.21.0 removed the v1 HTTP endpoints the harness called
(`/api/services`, `/api/traces`; release notes v2.21.0: "Feat(query)!: remove v1 http endpoints the ui
no longer calls", jaegertracing/jaeger#9260). Criterion 4 printed yes, but only because nothing was
read: an error page cannot show an absence. So run 1 says nothing about Ledger's spans either way.
The ingest side worked: 5/5 traces created, 20 jobs done, 0 dead.

Fix in this commit (harness only, criteria unchanged): the harness reads Jaeger's `/api/v3` HTTP API
as served by v2.23.0 (`cmd/jaeger/internal/extension/jaegerquery/internal/apiv3/http_gateway.go`:
`/api/v3/services`, `/api/v3/operations?service=`, `/api/v3/traces?query.serviceName=&query.operationName=
&query.startTimeMin=&query.startTimeMax=&query.searchDepth=`, RFC3339 times per `query_parser.go`;
response shapes from that directory's `snapshots/`), and parses OTLP JSON (`resourceSpans` ->
`service.name` resource attribute, span `name`, span `attributes`). Tightened, not loosened:
criterion 4 now counts only if the operations query returned a parsed `operations` list.

Run 2: the same four criteria. One run; its file is the verdict for O3.

## Run 2 result (reported unchanged) and run 3 (pre-registered here, before it runs)

Run 2, `docs/results/deploy/d1-otel-collector-20261125T212113Z.txt` (+ `.json`): FAIL against the
criteria (all four "no"). Every query got "curl: (7) Failed to connect to 127.0.0.1 port 19686" for
the whole 120 s poll: the port-forward to Jaeger had exited, and its stderr went to /dev/null, so the
cause is UNVERIFIED. Ingest again worked (20 jobs done, 0 dead). Nothing was learned about spans.

Debug step (no measurement): Jaeger 2.23.0 alone in `ledger-otel`, the same manifest; the
port-forward came up within 2 s and `GET /api/v3/services` answered `{"services":[]}`; the pod logged
"Everything is ready". Namespace deleted afterwards. This confirms the run 2 fix (the v3 API) and
points at the port-forward, not Jaeger.

Fix in this commit (harness only, criteria unchanged): the port-forward's output goes to the evidence
file; the harness waits until it answers and restarts it if it has exited (also during the services
poll); the Jaeger pod's state at query time is recorded.

Run 3: the same four criteria, the last run for O3 (second fix of at most three). Its file is the verdict.
