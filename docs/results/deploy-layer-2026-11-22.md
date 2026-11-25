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

## Run 2 (cont.), 2026-11-25: phase D2, Helm chart (4.12)

Branch `deploy/helm-chart` (stacked on `deploy/observability`; PR #30 must merge first).

| Task | Verdict | Evidence |
|---|---|---|
| 4.12 Helm chart | DONE in CI (PR open, not merged) | `deploy/helm/ledger/`; CI job `helm-chart`, run 45669184841 (https://github.com/hashithhh/ledger/actions/runs/45669184841/job/139399483977); excerpt `docs/results/deploy/d2-helm-ci-2026-11-25.txt` |

What the CI job proved on a kind v0.33.0 cluster (Kubernetes v1.37.0, GitHub `ubuntu-26.04` runner):
`helm lint --strict`; `helm template | kubeconform -strict` against 1.37.0 for three value sets
(7/5/7 resources valid); rendering without `image.tag` fails with the intended message; the image
built in the job, `kind load`ed, `helm install --wait` with the bundled Postgres: API, worker and
Postgres pods Running with 0 restarts; `/healthz` = `{"status":"ok","db":"ok"}` and
`ledger_queue_scrape_success 1` on `/metrics` through a port-forward; `helm test` Succeeded;
`helm upgrade` rolled the API out and `helm test` passed again.

Design changes from the loop prompt, with reasons:

- **Migrations run in an init container, not a `pre-install`/`PreSync` hook Job.** With the bundled
  Postgres, a pre-install hook (and Argo CD's PreSync, which Argo maps it to) runs before the
  StatefulSet exists, so the Job can never reach a database and the first install never finishes.
  The init container runs `ledger-entrypoint migrate` (idempotent `alembic upgrade head`) and retries
  every 2 s, up to 90 attempts, until the database answers. Old pods keep serving during the
  rollout (`maxUnavailable: 0`), the same ordering a pre-upgrade hook gives.
- **Liveness is TCP, readiness is `/healthz`.** `/healthz` answers 503 while the database is down;
  as a liveness probe it would restart every API pod during a database outage.
- **The Grafana dashboard is copied into the chart** (`dashboards/`), because Helm cannot read files
  outside the chart directory. CI (`cmp`) and `tests/test_helm_chart.py` fail if the copies differ.

Not shown: a real Prometheus scraping the pod annotations, the Grafana sidecar loading the
dashboard, and an install on the owner's laptop (4.13, phase D3).

## Run 2 (cont.), 2026-11-25: phase D3, Terraform local environment (4.18, 4.13)

Branch `deploy/terraform` (stacked on `deploy/helm-chart`).

| Task | Verdict | Evidence |
|---|---|---|
| 4.18 Terraform (code) | DONE in CI: `fmt -check`, `validate`, and a full `apply` on a GitHub runner | `deploy/terraform/`; jobs `terraform` and `local-env`, run 45670190412 (https://github.com/hashithhh/ledger/actions/runs/45670190412/job/139404514325); `docs/results/deploy/d3-local-env-ci-2026-11-25.txt` |
| 4.18 RAM gate on the laptop | NOT RUN | owner: `bash deploy/terraform/ram-gate.sh` |
| 4.13 chart running on the local cluster | NOT RUN on the laptop (vault: DONE only on the laptop). The same install into the Terraform-built cluster passed on the CI runner | owner: `bash deploy/terraform/smoke-chart.sh`; CI analogue in the evidence file above |

What the `local-env` job proved (GitHub `ubuntu-26.04` runner, 7,931 MiB RAM, NOT the laptop):
`terraform apply` with Argo CD and monitoring on created 11 resources; all Argo CD, Prometheus and
Grafana pods Running with 0 restarts; the chart installed into the Terraform-built cluster and
`helm test` Succeeded; Prometheus's stock `kubernetes-pods` job scraped the API
(`ledger_queue_scrape_success{namespace="ledger-smoke"} = 1`) and the worker (heartbeat series
present) through the chart's pod annotations; Grafana's sidecar loaded "Ledger operational" from the
chart's ConfigMap. Memory with cluster + Argo CD + monitoring up, before Ledger: kind node container
2.04 GiB, runner `available` 5,481 MiB (from 7,025 MiB before apply). This is a reference point for
the laptop's RAM gate, not a substitute for it.

Choices and sources (all checked 2026-11-25):

- kind provider `tehcyx/kind` 0.13.0 (registry, published 2026-10-22, maintained); `hashicorp/kubernetes`
  3.5.0, `hashicorp/helm` 3.3.0, `hashicorp/random` 3.9.1; the lock file is committed.
- Charts from the repos' `index.yaml`: `argo/argo-cd` 10.20.0 (Argo CD v3.6.3), `argo/argocd-apps`
  2.0.10, `prometheus-community/prometheus` 30.0.1 (server only: Alertmanager, kube-state-metrics,
  node-exporter and Pushgateway off), `grafana-community/grafana` 14.6.0 (the `grafana/helm-charts`
  index marks its `grafana` chart deprecated).
- The stages are flags (`enable_argocd`, `enable_monitoring`, `enable_gitops`), so `ram-gate.sh` can
  apply and measure one stage at a time. Token files are variables holding paths, read with `file()`
  only when `enable_gitops` is true. State is git-ignored and the scripts keep it mode 600.
- Both owner scripts refuse to run while an L8 perf session is running.

## Run 2 (cont.), 2026-11-25: phase D4, Argo CD GitOps (4.14)

Branch `deploy/gitops` (stacked on `deploy/terraform`).

| Task | Verdict | Evidence |
|---|---|---|
| `publish-image` gate in CI | BUILT; NOT RUN (it runs only on a push to `deploy/layer`; skipped on this branch, as designed) | `.github/workflows/ci.yml` job `publish-image`: `needs` all six test jobs, `packages: write` on that job only, tag `ghcr.io/hashithhh/ledger:<full sha>` |
| Argo CD substitutes `$ARGOCD_APP_REVISION` in Helm parameters (v3.6.3) | VERIFIED live on a CI runner, after the docs (argo-cd v3.6.3 `docs/user-guide/helm.md` "Build Environment", `build-environment.md`) | `docs/results/deploy/d4-argocd-ci-2026-11-25.txt`: sync revision `e20876d2…` = the commit, API image `ledger:e20876d2…`, `Synced Healthy`, pods Running with 0 restarts. Run 45674183811 |
| 4.14 GitOps on the laptop (merged PR -> CI image -> Argo CD sync, no manual apply) | NOT RUN | owner steps below; `deploy/argocd/gitops-evidence.sh` records and checks it |

The first CI attempt of this check failed on two bugs in the check itself, both fixed before the
passing run: the Application reads `Healthy` for an instant before any resource exists, and Argo CD
names the Helm release after the Application (`ledger-ci-api`, not `ledger-api`). One earlier
`local-env` failure was an image-registry rate limit (`ecr-public.aws.com` HTTP 429 on Argo CD's
Redis image); the re-run passed the apply.

What 4.14 still needs, all owner steps (merges were refused to this session by its safety check):
merge #30 -> #31 -> #32 -> this PR into `deploy/layer`; wait for `publish-image` on the last merge;
create the two token files; `terraform apply -var enable_argocd=true -var enable_gitops=true`
(plus `enable_monitoring` if the RAM gate allows); then the trivial NOTES.txt PR, merge it, and run
`bash deploy/argocd/gitops-evidence.sh`. 4.14 is DONE only if its sync revision, the merge SHA and
the API image tag are equal and only Argo CD's controller wrote to namespace `ledger`.
`field_managers.py` prints every writer; which manager name Argo CD v3.6.3 records is UNVERIFIED
until that run shows it.

Known gap: a commit Argo CD syncs before `publish-image` finishes starts new pods that sit in
`ImagePullBackOff` until the image exists (then the kubelet pulls it); old pods keep serving
(`maxUnavailable: 0`). A commit whose CI fails never gets an image, so it never rolls out.

## Run 3 (laptop), 2026-11-26: phases R and S (4.18 RAM gate, 4.13)

Run in `~/projects/Ledger-deploy`, detached at `origin/deploy/terraform` `3662c88` (#33 not merged).
`deploy/helm` and `deploy/terraform` are identical on `deploy/terraform` and `deploy/gitops`. L8 check
before each phase: no matching process; `~/projects/Ledger` at `57203d6`, untouched. Hardware: AMD
Ryzen 7 7735HS, 16 CPUs, 14,772 MiB RAM, 11,481 MiB swap, kernel 7.0.0-44-generic; Docker without sudo.

| Task | Verdict | Evidence |
|---|---|---|
| 4.18 RAM gate on the laptop | DONE: all three stages up, MemAvailable never below 9,791 MiB (gate 3,072 MiB). Stage 3 needed one manual retry (below) | `docs/results/deploy/ram-gate-20261125T191521Z.txt`, `docs/results/deploy/ram-gate-20261125T191521Z-stage3-retry.txt` |
| `ram-gate.sh` stops on a failed apply | FAILED (script bug) | see "Stage 3" below |
| 4.13 chart running on the local cluster | DONE: API, worker, Postgres Running with 0 restarts; `helm test` "Phase: Succeeded", `healthz ok: {'status': 'ok', 'db': 'ok'}` | `docs/results/deploy/d3-chart-smoke-20261125T192539Z.txt` (chart at `3662c88`) |
| 4.17 Prometheus scraping Ledger on the laptop | UNVERIFIED (Prometheus and Grafana were up during the smoke; the scrape was not queried before the script removed the release). CI showed it, run 45670190412 | - |
| 4.14 GitOps on the laptop | NOT RUN: #30-#33 open, both token files missing | - |

RAM (`free -m` "available"; kind node container from `docker stats`):

| Stage | MemAvailable MiB | kind node |
|---|---|---|
| 0 nothing up | 10,683 | - |
| 1 kind cluster | 9,933 | 551.5 MiB |
| 2 + Argo CD v3.6.3 | 9,872 | 1.098 GiB |
| 3 + Prometheus, Grafana (retry) | 9,791 | 1.85 GiB |

Stage 3: the script's third `terraform apply` FAILED. Helm timed out downloading `argo-cd-10.20.0.tgz`
and `prometheus-30.0.1.tgz` from `release-assets.githubusercontent.com` ("context deadline
exceeded"), so Prometheus and Grafana were not created. The script still wrote a
"stage 3: + Prometheus, Grafana" record and exited 0. That record (node 1.036 GiB) shows the
stage 2 state, not monitoring. Cause: `set -e` is ignored inside a function called from an `&&`/`||`
list, so `stage` carried on after `apply` failed. One manual retry with the same 3 GiB gate
applied 4 resources (Prometheus, Grafana, Grafana admin secret and password), and all 16 pods were
Running with 0 restarts. The fix (for example `apply ... || return 1` inside `stage`) belongs in the
`deploy/terraform` PR; not made in this run.

Notes:

- The kind provider writes the cluster kubeconfig (with a client key) to `deploy/terraform/ledger-config`,
  mode 600. `.gitignore` does not cover it. Not committed. An ignore rule is needed.
- The `*.apply.log` files stay local and are not committed (they hold signed, already-expired
  download URLs).
- The cluster is left up (Argo CD and monitoring applied) for phase G.
