# Pre-registration: O5, load test on Kubernetes (vault 4.7 analogue)

Committed before the run. One run of each configuration. **No pass/fail target**: this records
numbers with their conditions, nothing more.

What is measured, per configuration, by the existing harness `python -m ledger.bench.load`
(`src/ledger/bench/load.py`, unchanged), run as a Kubernetes Job inside the cluster (never through a
port-forward), against `http://ledger-api:8080` (the chart's Service):

- ingest: traces created / requested, 429s, errors, requests/s, turns/s, latency p50 / p95 / p99 / max
  of `POST /v1/traces` round trips (client side, in the Job pod);
- scoring: jobs done, dead, and jobs/s from ingest start until no job is queued or running
  (`--drain-timeout 900`; beyond it the report says "NOT drained").

Parameters, the same as the compose run in `docs/results-ledger.md` (Load row, 2026-09-30) for
context: `--total 1500 --concurrency 16 --turns 3`. SYNTHETIC traces, programmatic scorers only
(chart default `LEDGER_SCORERS=tool_call_correctness,path_efficiency`), content storage off.

Configurations, each a fresh install into namespace `ledger-load` (removed afterwards) so both start
from an empty database: (1) 1 API + 1 worker, (2) 2 API + 2 workers. Chart default resources, not
overridden: API, worker and Postgres each requests 50m CPU / 128Mi, limits 500m CPU / 512Mi; the
bundled Postgres is one pod. Load Job: requests 250m / 256Mi, limits 2 CPU / 1Gi. All on one kind
node on the owner's laptop, sharing it with Argo CD, Prometheus and Grafana. Script:
`scripts/k8s/load.sh` (committed with this file). A configuration is NOT RUN if MemAvailable < 3 GiB
before its install.

Comparison with the compose numbers is context only. The setups differ (Docker Desktop on Windows
vs kind on Linux, CPU limits of 500m per pod, kube-proxy in the path, the client in a pod), so they
are not comparable as a measure of Kubernetes overhead.
