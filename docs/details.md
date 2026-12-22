# Ledger: full details

The short version is in the [README](../README.md).

Turning production traces into an eval dataset is not new: Langfuse, Braintrust, LangSmith, MLflow,
Phoenix, Weave and Opik all let you add a trace to a dataset, LangSmith does it automatically by rule,
and Langfuse, Promptfoo and Braintrust run CI jobs that fail on regressions. Ledger is a self-hostable
service that aims to make that loop **auditable and measured**: every score carries a rationale and a
confidence flag, low scores become candidate regression cases that a **human must approve with a written
expected behaviour** (audited), and a CI gate re-runs promoted cases and exits non-zero on regressions
so a required check can block a merge.
The gate is shown only on synthetic data. Locally: 5 of 5 injected regression kinds caught when content is stored
(L5) and when it is erased after scoring (L5d), **1 of 5 with the default metadata-only storage (L5c)**. On
GitHub: a synthetic three-case Action test passes. Real-agent CI quality remains unmeasured. Ledger
**publishes measurements of its own pipeline**, including the ones that fail. It is an engineering and
measurement project, not a new product category.

## Prior art (and what is left to claim)

From a documentation sweep of 11 tools on 2026-09-29 (ADR-008). Several rows rest on a single fetch or
a vendor claim; the two "candidate" rows are absence-of-evidence findings from a subset of each tool's
docs.

| Capability | Already exists in | Ledger's claim? |
|---|---|---|
| Add a production trace to a dataset | Langfuse, Braintrust, LangSmith, MLflow, Phoenix, Weave, Opik (mostly a manual click) | No |
| Do it automatically by rule | LangSmith automation rules; Confident AI (vendor-claimed) | No |
| Per-step / trajectory scoring | Langfuse, LangSmith, Phoenix, Braintrust, DeepEval, Promptfoo, MLflow | No |
| CI job that fails on regression | Langfuse action, Promptfoo action, Braintrust (PR comment) | No |
| Dedup failing traces into distinct cases before promotion | Clustering for human review exists (Braintrust, LangSmith, MLflow); case-level dedup not found | **Not a Ledger feature (owner decision 2026-11-26, ADR-017).** Folding is off: the structural baseline (L4) and the embedding challenger (L4c) fired their kill threshold; only a synthetic redesign with a designer leak passed (L4b). Absence in other tools is UNVERIFIED |
| Judge reliability published and used as a gate | Not found in the tools checked (UNVERIFIED) | **Partly.** Ledger publishes judge **noise** (σ: L1, L1b), including a fired kill threshold for task completion; judge **validity** against human labels (L3) is not measured, and no code uses either as a gate |

## What it does

```
 agent ──▶ adapter (@trace client | OTel GenAI, version-pinned | Nexus manifests)
             │  POST /v1/traces   idempotent on turn_id = hash(project, trace_id, turn_index); 429 when saturated
             ▼
      FastAPI service ── API key per project and role (SHA-256 at rest); its label is the audit actor
             ▼
      Postgres: traces · turns · scores · cases · audit_log · jobs · eval_runs     (jobs = the queue)
             │  FOR UPDATE SKIP LOCKED · lease + fencing · capped retries · dead-letter
             ▼
      worker: 4 scorers -> (value, rationale, low_confidence)
             │  task completion, groundedness (LLM judge) · tool-call correctness, path efficiency (programmatic)
             │  score < case threshold -> candidate case (snapshot + draft expected behaviour + signature)
             ▼
      review page (/ui/) -> promote with expected behaviour + reason | discard -> audit_log
             ▼
      `ledger run` / GitHub Action: re-run the agent on each promoted case k times, re-score with the
      same scorer, compare to the case threshold -> exit 0 pass · 1 regression · 2 judge/infra failure
```

## Quick start

```bash
docker compose up -d --build            # db + migrations + api (:8080) + worker; review page at /ui/
docker compose run --rm api demo        # the whole loop once, on made-up conversations
```

For your own agent, create a project and one key per job ([ADR-024](adr/024-api-key-roles.md)). Each key is
printed once.

```bash
docker compose run --rm api admin create-project support --content 30d
docker compose run --rm api admin issue-key support bot    --role agent    --reason "sends traces"
docker compose run --rm api admin issue-key support ci     --role ci       --reason "runs the gate"
docker compose run --rm api admin issue-key support asha   --role reviewer --reason "approves cases"
```

| Role | Can do |
|---|---|
| `agent` | Send traces, and nothing else |
| `ci` | Run the gate and read its results. It cannot approve a case |
| `reviewer` | Read cases, conversations and the audit log; approve or discard |
| `full` | Everything. The default, so that older scripts keep working |

### What is stored, and for how long

`--content` sets the project's policy ([ADR-025](adr/025-content-retention-and-erasure.md)). Change it later with
`admin set-content`.

| Policy | Questions, answers, tool arguments and results | Planted regressions caught |
|---|---|---|
| `never` (default) | Never stored. The AI scorers cannot run, and approving a case needs a question typed by the reviewer (ADR-013b) | 1 of 5 (L5c) |
| `scored` | Erased once scored and reviewed. An approved case keeps its question | 5 of 5 (L5d) |
| `30d`, `12h` | The same, but not before this time has passed | as `scored` |
| `forever` | Kept until an operator erases it | 5 of 5 (L5) |

To act on a deletion request, erase one conversation with every copy, including cases and gate runs made
from it:

```bash
docker compose run --rm api admin erase-trace support TRACE_ID --reason "customer request 114"
```

Scores, tool names, timings and past gate verdicts stay. The audit log cannot be changed, so reviewers should
not paste personal data into it. Backups and database vacuuming belong to whoever runs PostgreSQL.

Send traces with the Python client (`pip install .` needs only `httpx`):

```python
from ledger.client import LedgerClient, Tracer

tracer = Tracer(LedgerClient("http://127.0.0.1:8080", api_key), agent="support-bot", model="my-model")

@tracer.tool
def lookup(order_id: str) -> dict: ...

@tracer.trace
def answer(question: str) -> str:
    tracer.record_context(documents)
    return ...
```

or import an OTLP/JSON export (`ledger.adapters.otel.convert`, GenAI semconv pinned and marked where
unverified), or Nexus attribution manifests (`python -m ledger.adapters.nexus`, read-only). The judge is
any OpenAI-compatible endpoint (`LEDGER_JUDGE_BASE_URL`, `_MODEL`, `_TEMPERATURE`; see `.env.example`);
without one only the programmatic scorers run.

Docker Compose and the Helm chart default the task-completion scorer to the frozen L1b decomposed
implementation (ADR-006a, accepted 2026-11-26, provisional because L3 was not measured; the library default
stays `original`); set LEDGER_TASK_COMPLETION_MODE=original to use the P0
prompts instead. Enable it with LEDGER_SCORERS=task_completion,groundedness and your judge configuration. The local L1b run used ledger-judge-qwen3-4b-8k, temperature 0.3,
LEDGER_JUDGE_MAX_TOKENS=2048, and
LEDGER_JUDGE_EXTRA_BODY={"response_format":{"type":"json_object"}}.
The implementation preserves the frozen prompt and {0, 0.5, 1} aggregation, derives a rationale from
the checks, and conservatively sets low confidence when a nullable check is null. Noise was measured
on synthetic turns; correctness against human labels remains unmeasured. Changing the mode changes
the scorer version: old cases require their original version and return an infrastructure error if
the worker cannot supply it. To accept a new version for a whole suite, use `admin upgrade-cases`, which is
audited. See [ADR-020](adr/020-pin-replay-scorer-version.md), [ADR-021](adr/021-opt-in-decomposed-task-completion.md)
and [ADR-026](adr/026-metadata-only-repeats-and-scorer-upgrades.md).

With an AI judge a worker spends most of its time waiting. `LEDGER_WORKER_CONCURRENCY=8` lets one worker score
eight jobs at once ([ADR-023](adr/023-cost-per-job-must-not-grow-with-history.md)).

For the existing Nexus query API, use [the Ledger-side bridge](runbooks/nexus-gate.md). It
requires no Nexus application changes and supports task-completion-only suites (Nexus records no tool calls, so
tool_call_correctness and path_efficiency are not measured on Nexus: owner decision 2026-11-26, option A); context/tool evidence
is unavailable from the synchronous response.

Review and gate:

```bash
ledger pending                         # or open http://127.0.0.1:8080/ui/
ledger promote 12 --expected "One search call, then answer from the result" --reason "loops on search"
ledger run --agent my_agent.entry:answer         # the gate; --agent-url for an HTTP agent
ledger diff 41 42                                # what changed between two gate runs
```

In GitHub Actions: `uses: <owner>/ledger@<ref>` (see `action.yml` and `docs/examples/ledger-gate.yml`);
it is designed to name each failing case with the expected behaviour it broke. The Action is built and
linted and **exercised on GitHub against a synthetic three-case suite**: the unchanged agent passes,
and an injected path loop returns regression. [The verified run](https://github.com/hashithhh/ledger/actions/runs/37824388429)
also builds the image and checks Compose recovery. The Nexus gate status is **CI timing not measured**.

## Deploy

Three ways to run Ledger, each with what has been shown so far.

**Compose (one host).** The quick start above: `docker compose up` runs Postgres, migrations, the
API and the worker. CI's `image-and-compose-smoke` job builds the image and runs
`scripts/compose_smoke.sh` (`/healthz` 200, 503 with the database stopped, 200 again; the worker
survives a database restart).

**Helm chart** (`deploy/helm/ledger/`, values in `values.yaml`):

- `image.tag` is required (a full commit SHA in GitOps); rendering without it fails.
- Every secret comes from one pre-created Secret, `secrets.existingSecret` (keys `postgres-password`,
  or `database-url` for an external database, and optional `metrics-token`). The chart never
  generates a password.
- Migrations run in an init container of the API and worker pods (`ledger-entrypoint migrate`,
  retried until the database answers), not in a pre-install hook Job: with the bundled Postgres a
  hook Job runs before the database exists and never finishes (reasons in
  [the results log, run 2](results/deploy-layer-2026-11-22.md)).
- Readiness is `/healthz`, liveness is TCP; Prometheus scrape annotations on API and worker pods; the
  "Ledger operational" Grafana dashboard as a ConfigMap for the Grafana sidecar.
- Shown: CI's `helm-chart` job on a kind cluster (lint, kubeconform, install, `helm test`, upgrade),
  [`d2-helm-ci-2026-11-25.txt`](results/deploy/d2-helm-ci-2026-11-25.txt); an install on the
  owner's laptop with `helm test` Succeeded,
  [`d3-chart-smoke-20261125T192539Z.txt`](results/deploy/d3-chart-smoke-20261125T192539Z.txt).

**Terraform local environment** (`deploy/terraform/`, see its README): a kind cluster, then three
flags: `enable_argocd`, `enable_monitoring` (Prometheus server and Grafana) and `enable_gitops` (repo
credentials, image pull secret, the Argo CD Application; token files are read from paths, never
passed as values). `ram-gate.sh` applies the stages one at a time and records memory after each.
Shown: a full apply in CI,
[`d3-local-env-ci-2026-11-25.txt`](results/deploy/d3-local-env-ci-2026-11-25.txt); the RAM gate on
the owner's laptop with all three stages up (stage 3 needed one manual retry after a chart download
timeout),
[`ram-gate-20261125T191521Z.txt`](results/deploy/ram-gate-20261125T191521Z.txt) and
[`ram-gate-20261125T191521Z-stage3-retry.txt`](results/deploy/ram-gate-20261125T191521Z-stage3-retry.txt).

**GitOps with Argo CD** (`deploy/argocd/ledger-app.yaml`): the Application tracks `deploy/layer` and
sets `image.tag` to the synced commit (`$ARGOCD_APP_REVISION`). The gate is CI's `publish-image` job:
it pushes `ghcr.io/hashithhh/ledger:<full commit sha>` only for a push to `deploy/layer` whose test
jobs all passed, so a commit whose CI failed has no image and its new pods cannot start, while
`maxUnavailable: 0` keeps the old pods serving. Shown: Argo CD substituting the revision on a CI
runner, [`d4-argocd-ci-2026-11-25.txt`](results/deploy/d4-argocd-ci-2026-11-25.txt).
The end-to-end flow on the owner's kind cluster (vault 4.14) was recorded on 2026-11-26 by
`deploy/argocd/gitops-evidence.sh`: merge `c7f6945` on `deploy/layer`, CI's `publish-image` succeeded,
Argo CD synced that revision, the API pod ran the image tagged with that SHA, and only Argo CD's
controller wrote the chart's resources,
[`d4-gitops-20261126T061835Z.txt`](results/deploy/d4-gitops-20261126T061835Z.txt). One laptop
cluster, one sync.

**Other deployment items** (owner's laptop, kind; [the overnight report](results/deploy/overnight-2026-11-26.md)):

- 4.16 OpenTelemetry traces reach a collector: PASS on run 3,
  [`d1-otel-collector-20261125T212537Z.txt`](results/deploy/d1-otel-collector-20261125T212537Z.txt).
- 4.17 Prometheus scrapes the worker: PASS on run 3,
  [`d3-laptop-worker-scrape-20261125T211301Z.txt`](results/deploy/d3-laptop-worker-scrape-20261125T211301Z.txt).
- 4.15 autoscaling: not run.
- Load on Kubernetes (O5, no target): one run per configuration,
  [`k8s-load-20261125T215506Z.txt`](results/deploy/k8s-load-20261125T215506Z.txt); not comparable
  with the Compose load row.
- Crash safety on Kubernetes (O4, an L7 analogue): **no valid verdict**. Runs 2 and 3 were incomplete,
  and no job was re-claimed, so the lease-expiry path was not exercised. The SIGKILL redesign (O4b,
  [pre-registration](results/deploy/preregistration-o4b-k8s-sigkill.md)) ended **INCOMPLETE**:
  19 of 40 kills were confirmed (the harness's restart window was shorter than kubelet's back-off);
  0 lost, 0 double-scored, 40 jobs re-claimed
  ([report](results/deploy/k8s-sigkill-20261126T151846Z.txt)).

## Measurements

The [results ledger](results-ledger.md) records the pre-registered targets, kill thresholds,
run conditions, and evidence. Each verdict below applies to the stated setup.

| Row | Status | Evidence and limits |
|---|---|---|
| L1 (P0 v2) | **FAIL** (local task completion), **PASS** (local groundedness) | Local Qwen3 4B task-completion σ_B = 0.305 crossed the 0.25 kill threshold on 15 turns. The local replicate also failed at 0.291. Groq was **AMBER** on task completion (σ_B = 0.171) and **PASS** on groundedness on 7 synthetic turns. P0 labels were AI-written. |
| L1b | **PASS** (local decomposed), **AMBER** (local original), **INCOMPLETE** (Groq comparator) | Local decomposed σ_A = 0.000, σ_B = 0.041, paraphrase gap 0.017 on 30 synthetic templated turns without labels. The original prompts on those turns had σ_B = 0.148 and gap 0.183. The Groq comparator stopped at 267/660 calls without a verdict. |
| L1 final | **AMBER** (task completion σ 0.130), **PASS** (groundedness σ 0.096) | Local Qwen3 4B judge on 80 real Nexus turns, 3,520 calls, 0 parse failures: below the 0.25 kill threshold, above the 0.10 target. Noise comes from prompt paraphrases, not repeats. σ does not depend on the labels; turn set = the 80 L3 turns. [Results ledger](results-ledger.md) |
| L2 | **PASS** | 209 distinct questions answered and ingested from the frozen 220-question scripted Nexus workload (target ≥ 200), 2026-12-15. Closed at 209 by owner decision with 8 retries of earlier-errored questions not rerun; see the [results ledger](results-ledger.md). |
| L3 | **NOT MEASURED** (owner decision) | Three owner label passes on 80 real Nexus turns. Passes 1–2 were all yes/yes, so the pre-registered runner (≥ 10 of each task-completion class) refused before scoring. Pass 3 had both classes but was entered in 66 s (under 1 s per turn) after the rule was known, and the owner chose not to score it. No agreement statistic exists. [Results ledger](results-ledger.md) |
| L4 | **FAIL** | Structural signature on synthetic seeded labels, precision 49.3%, recall 100%. The 70% precision kill threshold fired. |
| L4b | **PASS** | Content-aware signature, 100% precision and recall on held-out synthetic pairs. Features were designed with knowledge of the seeded failure mechanisms. |
| L4c | **FAIL** | Embedding challenger, 49.0% precision and 100% recall on the held-out synthetic pairs. The precision kill threshold fired. |
| L5 | **PASS** | Caught 5/5 injected regression kinds with content storage on. The suite was built from the same failure kinds, using a deterministic agent and judge. |
| L5b | **DESCOPED** (not measured) | The false-block rate on a non-deterministic agent with a real judge is not measured: the owner's 2026-12-04 decision cut the 20-run campaign (estimated Groq cost 138,000 tokens per promoted case). [Scope decision](decisions/descope-2026-12-04.md). A 2026-09-30 fixture run gave 0/20 false blocks, but its agent and judge were deterministic, so it could not fail and does not count as L5b. |
| L5c | **FAIL** | Metadata-only gate caught 1/5 injected regression kinds (`path_loop`), as predicted. The kill threshold fired. The agent was deterministic and the reviewer simulated. |
| H1, H2 | **PASS** | With 1,000,000 finished jobs, claiming one takes 1.14 ms at p95 (179.6 ms before the fix) and one worker loop scores 279 jobs/s, 90% of its speed with none (2.7 jobs/s before). Medians of three rounds, one laptop, code scorers only. [Method](results/history-preregistration.md) |
| L5d | **PASS** | Content erased as soon as it was scored: 5/5 kinds caught, 0/20 false blocks, and 0 of 16,952 turns held content at the end. Same deterministic agent and judge as L5. [Method](results/l5d-preregistration.md) |
| L5c-b | **PASS** (by construction) | 0/20 false blocks on the unchanged metadata-only fixture. The agent was deterministic, so this run could not fail; it says nothing about flakiness. |
| L6 | **DESCOPED** (not measured) | CI timing not measured. |
| L7 | **PASS** | 0 turns lost and 0 double-scored over 100 trials and 2,000 turns, with a fake judge. The re-run reproduced the result. |
| L8 | **PASS** | Worse CV 0.108%, session spread 0.294%, baseline 62.31 tok/s over five sessions. [L8 result](results/l8-result.md) |
| L9 | **DESCOPED** (not measured) | Performance gate detection of injected slowdowns, unmeasured. |
| L10 | **DESCOPED** (not measured) | Performance gate false blocks on the unchanged model, unmeasured. |
| Load | **MEASURED** (no target) | Single synthetic Compose run at 67.2 requests/s (201.5 turns/s), ingest p50 224 ms and p95 279 ms. Scoring drained 70 jobs/s with two programmatic scorers. |

The performance gate claim is **baseline measured, L8 PASS; false-block and detection not validated**.

<details>
<summary>Supporting and historical ledger entries</summary>

| Ledger entry | Status | Evidence and limits |
|---|---|---|
| 2026-09-30 · L4 embedding challenger availability | **NOT MEASURED** on that date | Local embedding model was unavailable. L4c subsequently measured the challenger. |
| 2026-10-01 · L1 local replicate | **FAIL** on task completion, **PASS** on groundedness | Both 660-call local runs crossed the task-completion kill threshold. |
| 2026-10-01 · L7 re-run | **PASS** | 0 lost or double-scored over 100 trials. The stderr reset was investigated separately. |
| 2026-10-01 · L1 diagnostics | **EXPLORATORY** | Post-hoc paraphrase analysis on the same P0 calls kept the P0 verdicts. |
| 2026-12-22 · L7 re-run | **PASS** | 0 lost or double-scored over 100 `SIGKILL`s on Linux with a durable database, after the queue index changed. |
| 2026-10-02 · L7 stderr diagnostic | **MECHANISM VERIFIED** | Reset reproduced in 5/5 kill trials and 0/5 controls. The original instance was not re-observed. |
| 2026-10-02 · L1b comparator stop cause | **INCOMPLETE** | Recorded the token-per-day limit as the stop cause by elimination at 267/660 calls. |
| 2026-10-02/03 · Repository test reference | **FAIL** on then-main | 12 failing review cases reproduced in local and hosted test runs. |
| 2026-10-02 · L2 dry run | **FIXTURE ONLY** | Synthetic workload and Nexus-shaped database exercised the two ingest paths. The L2 count is pending. |
| 2026-10-03 · Ingest saturation overshoot | **EXPLORATORY** (no target) | No overshoot observed with the four-trace race setup. A 200-turn request overshot its cap by 199 jobs. |
| 2026-10-04 · Test reference, run 6 | **FAIL** on then-main, **PASS** on prepared branch | Main reproduced 12 failures. The prepared branch passed 698 tests. |
| 2026-10-04 · Repository CI timing | **MEASURED** (repository CI) | Run 37000555947 took 84 s and the Python test step failed. L6 remains descoped. |
| 2026-10-04 · Test reference, run 7 | **FAIL** on then-main, **PASS** on prepared branches | Main reproduced 12 failures. Prepared branches passed 723 and 743 tests. |
| 2026-10-08 · Integrated service verification | **PASS** | Full Python suite passed 768 tests and React passed 21 on synthetic fixtures. |
| 2026-10-08 · Hosted CI and composite Action | **PASS** | Run 37824388429 passed. The unchanged synthetic agent passed all 3 cases and the injected loop regressed all 3. |
| 2026-10-09 · Final hosted CI for completion branch | **PASS** | Run 37825307927 passed, including the same synthetic Action checks. Full local Python suite passed 786 tests. |
| 2026-11-21 · L1b deployment clarification | **HISTORICAL STATUS** | The scorer was opt-in on that date. Compose and Helm later defaulted to decomposed mode provisionally until L3. |

</details>

## Release status

The release scope was L2 (Nexus scripted workload), L3 (agreement with blind human labels), L1 final
(judge noise), and the release itself. [Scope decision, 2026-12-04](decisions/descope-2026-12-04.md)

- [x] L2 recorded: 209 of a 200 target (2026-12-15).
- [x] L1 final recorded: amber on task completion, pass on groundedness (2026-12-15).
- [x] L3 recorded as **not measured** (2026-12-15). No agreement number exists.
- [x] Historical publication scan recorded. [Scan report](archive/review/publish-readiness-scan.md#historical-scan-of-2026-11-12)
- [x] Release-prep additions checked for common personal identifiers. No matches in the added lines.
- [ ] Complete the owner-specific identifier scan of files and diffs. Gitleaks found 0 leaks on 2026-12-14
  ([release check](archive/review/release-check-2026-12-14.md)). A 2026-12-14 search for four owner identifiers
  found 0 matches in 675 commits ([scan report](archive/review/identifier-scan-2026-12-14.md)), but it is not the
  full owner list, and old commit metadata keeps the owner's name and address by decision D1.
  [Issue #12](https://github.com/hashithhh/ledger/issues/12)
- [x] Historical commit author emails accepted on 2026-11-12. [Release decision D1](decisions/release.md)
- [x] Repository made public on 2026-12-14.

## What is not shown

- **Task-completion validity is not measured**, because L3 was not measured. The decomposed scorer has been the provisional
  Compose/Helm default since 2026-11-26 based on the synthetic L1b noise result (ADR-006a).
- **No human agreement.** The P0 labels were written by an AI assistant, not a person. L3 (blind owner
  labels) was not measured: three labelling passes gave no usable agreement number.
- **No dedup claim.** L4 and L4c fired their kill threshold on synthetic data; L4b passed only on
  synthetic data with a designer leak. Folding is off by default (ADR-017) and nothing is measured on real traces.
- **No encryption by Ledger.** Stored content is as safe as the PostgreSQL server and its backups.
- **No production traffic** anywhere in these numbers.
- **No flaky-agent result.** L5, L5b's fixture run and L5c-b used a deterministic agent; the stochastic L5b
  campaign was descoped, so the flake policy has never been exercised.
- With content storage off (the default), the gate only sees what metadata shows: L5c caught 1 of 5 injected
  regression kinds (path_loop), on a deterministic agent with a simulated reviewer supplying the replay input.

## Non-goals

- **Not an observability tool.** Langfuse and Phoenix own tracing; Ledger adapts to their output.
- **No score-trend dashboard.** The page shows cases to review, approved tests and gate runs.
- **No user accounts or single sign-on.** API keys per project, each with one role.
- **No Redis/Celery/Kafka.** The queue is Postgres.
- No hosted service, no model training, no labelling UI beyond approve/discard, no LangChain adapter.
- **No auto-promotion.** A human approves every case.
- **No bare numbers.** Every score carries a rationale.
- **No claim of "production traces".** The datasets here are synthetic or a scripted workload, and say so.

## Repository

| Path | What |
|---|---|
| `src/ledger/api/` | FastAPI: ingest, turns, promotion, audit, eval runs, stats |
| `src/ledger/queue.py`, `worker.py`, `scoring.py`, `scorers/` | the Postgres queue, the worker, the four scorers |
| `src/ledger/cases.py`, `dedup.py`, `gate.py` | candidate cases, structural signatures, gate rules |
| `src/ledger/auth.py`, `retention.py`, `admin.py` | key roles, content policies and erasing, operator commands |
| `src/ledger/demo.py` | the one-command demo |
| `src/ledger/perf_*.py`, `scripts/perf/` | the performance gate for local models (ADR-022). Its files stay where they are because recorded evidence holds their hashes |
| `src/ledger/client.py`, `cli.py`, `github.py`, `adapters/`, `workload.py` | client, CLI, Action output, adapters, workload runner |
| `src/ledger/examples/seeded_agent.py` | deterministic agent with 5 switchable regressions (synthetic) |
| `src/ledger/bench/` | harnesses for every measurement: L4 to L7, load, and cost against history |
| `migrations/` | Alembic, raw SQL only |
| `web/` | the review page (React + TypeScript) and its recorded demo |
| `deploy/` | Helm chart, Terraform local environment (kind, Argo CD, Prometheus, Grafana), Argo CD Application, Grafana dashboard |
| `docs/adr/` | decisions; 009+ are provisional until measured |
| `docs/archive/` | working notes that older records refer to |
| `probe/` | the P0 judge probe (separate, frozen); `probe/v3/` is the L1b follow-up |

Licensed under Apache-2.0.
