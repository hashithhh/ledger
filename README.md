# Ledger

[Current progress](docs/progress.md) · [Architecture](docs/architecture.md)

Turning production traces into an eval dataset is not new: Langfuse, Braintrust, LangSmith, MLflow,
Phoenix, Weave and Opik all let you add a trace to a dataset, LangSmith does it automatically by rule,
and Langfuse, Promptfoo and Braintrust run CI jobs that fail on regressions. Ledger is a self-hostable
service that aims to make that loop **auditable and measured**: every score carries a rationale and a
confidence flag, low scores become candidate regression cases that a **human must approve with a written
expected behaviour** (audited), and a CI gate re-runs promoted cases and exits non-zero on regressions
so a required check can block a merge.
The gate is shown only on synthetic data. Locally: 5 of 5 injected regression kinds caught with content storage
on (L5), **1 of 5 with the default metadata-only storage (L5c)**. On GitHub: a synthetic three-case Action test
passes. Real-agent CI quality remains unmeasured. Ledger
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
      FastAPI service ── per-project API key (SHA-256 at rest); the key's label is the audit actor
             ▼
      Postgres: traces · turns · scores · cases · audit_log · jobs · eval_runs     (jobs = the queue)
             │  FOR UPDATE SKIP LOCKED · lease + fencing · capped retries · dead-letter
             ▼
      worker: 4 scorers -> (value, rationale, low_confidence)
             │  task completion, groundedness (LLM judge) · tool-call correctness, path efficiency (programmatic)
             │  score < case threshold -> candidate case (snapshot + draft expected behaviour + signature)
             ▼
      review queue (/ui/, the only UI) -> promote with expected behaviour + reason | discard -> audit_log
             ▼
      `ledger run` / GitHub Action: re-run the agent on each promoted case k times, re-score with the
      same scorer, compare to the case threshold -> exit 0 pass · 1 regression · 2 judge/infra failure
```

## Quick start

```bash
docker compose up -d --build            # db + migrations + api (:8080) + worker; review queue at /ui/
docker compose run --rm api admin create-project demo --store-content
docker compose run --rm api admin issue-key demo ci --reason "CI gate"     # prints the key once
export LEDGER_API_KEY=ldg_...
```

**Content storage is off by default** (ADR-013, kept by the owner): a project created without
`--store-content` keeps metadata only (tool names, error flags, durations, schemas). Then the LLM
scorers do not run and case snapshots carry no question or answer, so promoting such a case requires a
reviewer-supplied replay input (ADR-013b, accepted option B; without one the promotion is refused with 409; tests in `tests/test_replay_input.py`). Measured on such a
project (L5c): the gate caught **1 of 5** injected regression kinds, the only one visible in metadata. The test projects and the seeded-failure example agent opt in explicitly.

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
implementation (ADR-006a, accepted 2026-11-26, provisional until the L3 human labels; the library default
stays `original` until the owner's scorer rewrite); set LEDGER_TASK_COMPLETION_MODE=original to use the P0
prompts instead. Enable it with LEDGER_SCORERS=task_completion,groundedness and your judge configuration. The local L1b run used ledger-judge-qwen3-4b-8k, temperature 0.3,
LEDGER_JUDGE_MAX_TOKENS=2048, and
LEDGER_JUDGE_EXTRA_BODY={"response_format":{"type":"json_object"}}.
The implementation preserves the frozen prompt and {0, 0.5, 1} aggregation, derives a rationale from
the checks, and conservatively sets low confidence when a nullable check is null. Noise was measured
on synthetic turns; correctness against human labels remains unmeasured. Changing the mode changes
the scorer version: old cases require their original version and return an infrastructure error if
the worker cannot supply it. See [ADR-020](docs/adr/020-pin-replay-scorer-version.md) and
[ADR-021](docs/adr/021-opt-in-decomposed-task-completion.md).

For the existing Nexus query API, use [the Ledger-side bridge](docs/runbooks/nexus-gate.md). It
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
  [the results log, run 2](docs/results/deploy-layer-2026-11-22.md)).
- Readiness is `/healthz`, liveness is TCP; Prometheus scrape annotations on API and worker pods; the
  "Ledger operational" Grafana dashboard as a ConfigMap for the Grafana sidecar.
- Shown: CI's `helm-chart` job on a kind cluster (lint, kubeconform, install, `helm test`, upgrade),
  [`d2-helm-ci-2026-11-25.txt`](docs/results/deploy/d2-helm-ci-2026-11-25.txt); an install on the
  owner's laptop with `helm test` Succeeded,
  [`d3-chart-smoke-20261125T192539Z.txt`](docs/results/deploy/d3-chart-smoke-20261125T192539Z.txt).

**Terraform local environment** (`deploy/terraform/`, see its README): a kind cluster, then three
flags: `enable_argocd`, `enable_monitoring` (Prometheus server and Grafana) and `enable_gitops` (repo
credentials, image pull secret, the Argo CD Application; token files are read from paths, never
passed as values). `ram-gate.sh` applies the stages one at a time and records memory after each.
Shown: a full apply in CI,
[`d3-local-env-ci-2026-11-25.txt`](docs/results/deploy/d3-local-env-ci-2026-11-25.txt); the RAM gate on
the owner's laptop with all three stages up (stage 3 needed one manual retry after a chart download
timeout),
[`ram-gate-20261125T191521Z.txt`](docs/results/deploy/ram-gate-20261125T191521Z.txt) and
[`ram-gate-20261125T191521Z-stage3-retry.txt`](docs/results/deploy/ram-gate-20261125T191521Z-stage3-retry.txt).

**GitOps with Argo CD** (`deploy/argocd/ledger-app.yaml`): the Application tracks `deploy/layer` and
sets `image.tag` to the synced commit (`$ARGOCD_APP_REVISION`). The gate is CI's `publish-image` job:
it pushes `ghcr.io/hashithhh/ledger:<full commit sha>` only for a push to `deploy/layer` whose test
jobs all passed, so a commit whose CI failed has no image and its new pods cannot start, while
`maxUnavailable: 0` keeps the old pods serving. Shown: Argo CD substituting the revision on a CI
runner, [`d4-argocd-ci-2026-11-25.txt`](docs/results/deploy/d4-argocd-ci-2026-11-25.txt).
The end-to-end flow on the owner's kind cluster (vault 4.14) was recorded on 2026-11-26 by
`deploy/argocd/gitops-evidence.sh`: merge `c7f6945` on `deploy/layer`, CI's `publish-image` succeeded,
Argo CD synced that revision, the API pod ran the image tagged with that SHA, and only Argo CD's
controller wrote the chart's resources,
[`d4-gitops-20261126T061835Z.txt`](docs/results/deploy/d4-gitops-20261126T061835Z.txt). One laptop
cluster, one sync.

**Other deployment items** (owner's laptop, kind; [the overnight report](docs/results/deploy/overnight-2026-11-26.md)):

- 4.16 OpenTelemetry traces reach a collector: PASS on run 3,
  [`d1-otel-collector-20261125T212537Z.txt`](docs/results/deploy/d1-otel-collector-20261125T212537Z.txt).
- 4.17 Prometheus scrapes the worker: PASS on run 3,
  [`d3-laptop-worker-scrape-20261125T211301Z.txt`](docs/results/deploy/d3-laptop-worker-scrape-20261125T211301Z.txt).
- 4.15 autoscaling: not run.
- Load on Kubernetes (O5, no target): one run per configuration,
  [`k8s-load-20261125T215506Z.txt`](docs/results/deploy/k8s-load-20261125T215506Z.txt); not comparable
  with the Compose load row.
- Crash safety on Kubernetes (O4, an L7 analogue): **no valid verdict**. Runs 2 and 3 were incomplete,
  and no job was re-claimed, so the lease-expiry path was not exercised. The SIGKILL redesign (O4b,
  [pre-registration](docs/results/deploy/preregistration-o4b-k8s-sigkill.md)) ended **INCOMPLETE**:
  19 of 40 kills were confirmed (the harness's restart window was shorter than kubelet's back-off);
  0 lost, 0 double-scored, 40 jobs re-claimed
  ([report](docs/results/deploy/k8s-sigkill-20261126T151846Z.txt)).

## Measurements

Only numbers from real runs, with their conditions, are recorded — in
[`docs/results-ledger.md`](docs/results-ledger.md), whose targets and kill thresholds were copied from the
design before any number existed and are never edited. Current status:

| Row | What | Status |
|---|---|---|
| L1 | Judge noise (σ) at shipping temperature | **measured (P0 v2, 15 turns): local Qwen3 4B judge FIRE on task completion (σ_B 0.305; a replicate gave 0.291) and PASS on groundedness (σ_B 0.098); Groq gpt-oss-120b comparator AMBER on task completion (σ_B 0.171) and PASS on groundedness (σ_B 0.067), on 7 synthetic turns only.** Labels were written by Claude, not the owner, so agreement numbers are AI-vs-AI. ADR-006 accepted by the owner (2026-10-01): local judge as the groundedness default only, no measured task-completion default |
| L1b | Decomposed task-completion scorer (yes/no checks, score computed by code) | **measured (local Qwen3 4B, 30 fresh synthetic turns): decomposed scorer PASS (σ_A 0.000, σ_B 0.041, paraphrase gap 0.017); the original prompts on the same turns AMBER (σ_B 0.148, gap 0.183).** 30 synthetic templated turns, no labels; σ measures noise, not correctness; PASS is weak evidence (the same turns moved the original prompts from FIRE in P0 to AMBER). Groq comparator incomplete (267/660), no verdict. ADR-006a (decomposed scorer as the local default) was accepted on 2026-11-26, provisional until L3; Compose and the Helm chart now default to it (`original` opts out). Human-label validity remains unmeasured |
| L2 | ≥ 200 turns from a scripted Nexus workload | not run: owner. A synthetic dry run of the workload runner and the Nexus adapter passed on 2026-10-02 (not counted) |
| L3 | Scorer vs blind hand labels (ρ, κ) | not run: owner labels |
| L4 | Dedup precision on a labelled pair set | **measured: structural baseline P 49.3%, R 100% — below the 70% kill threshold**; folding is therefore off by default (ADR-017) |
| L4b | Content-aware signature, tuned on a train split, one test run | **measured: P 100%, R 100% on synthetic data, with a designer leak** (the features were chosen after reading how the seeded agent injects each fault); not evidence for real agents: dedup is unvalidated on real traces and folding stays off |
| L4c | Embedding challenger (nomic-embed-text) | **measured: P 49.0%, R 100% — kill threshold fired**, no better than the structural baseline |
| L5 | Injected regressions caught (5 kinds) | **measured: 5/5** (suite built from the same kinds; deterministic agent and judge) |
| L5b | False-block rate on an unchanged agent (20 runs) | **measured: 0/20** — certain by construction here (deterministic agent and judge); the real test is the owner's |
| L5c | Gate on a metadata-only project (content off, the default) | **measured: 1/5 caught (path_loop only) — kill threshold fired**, as predicted before the run; 0/20 false blocks (certain by construction). Deterministic agent, programmatic scorers, simulated reviewer supplying the replay input |
| L6 | CI wall-clock of the gate in an agent repository | DESCOPED 2026-12-04 (owner): not measured |
| Load | Ingest and scoring throughput (no target) | **measured: 67.2 req/s (201.5 turns/s), p50 224 ms, p95 279 ms; scoring 70 jobs/s with the two programmatic scorers only** (no judge: throughput with an LLM judge is unmeasured and bounded by the judge) on the compose defaults, hardware in the ledger |
| L7 | Worker crash mid-batch, 100 trials | **measured: 0 lost / 0 double-scored** (2000 turns, 98 kills mid-job), with a **fake judge**; a re-run on 2026-10-01 gave the same |
| L8 | Performance gate: run-to-run decode noise on the unchanged local model (ADR-022) | **measured: PASS** — worse CV 0.108% (target ≤ 1%), session spread 0.29%, 5 sessions over 3 days; baseline **B = 62.31 tok/s** ([`l8-result.md`](docs/results/l8-result.md); pre-registered in [`perf-gate-preregistration.md`](docs/results/perf-gate-preregistration.md), amendments 6–8) |
| L9-L10 | Performance gate: detection of injected slowdowns, false blocks on the unchanged model | DESCOPED 2026-12-04 (owner): not measured |

The performance gate claim is **baseline measured, L8 PASS; false-block and detection not validated**.

L4, L4b, L4c, L5 and L5b use the synthetic workload, the deterministic seeded-failure agent and a
deterministic reference judge; L7 uses a fake judge. None of them says anything about an LLM judge's
quality; only L1 and L1b used real judges. The writeup: [`docs/writeup.md`](docs/writeup.md).

## Definition of done

The release scope is L2 (Nexus scripted workload), L3 (blind-label agreement), L1 final (judge
noise), L5b (false blocks on the unchanged stochastic agent with a real judge), and the release.
The ownership block (personal rewrites and explanations) is post-release.
[Owner scope decision, 2026-12-04](docs/decisions/descope-2026-12-04.md).

## What is not shown

- **No shipped default judge for task completion.** The local judge fired L1's kill threshold with the original
  prompts; a decomposed scorer passed L1b's noise target on 30 synthetic turns (weak evidence, no labels) and is
  the Compose/Helm default since 2026-11-26 (ADR-006a, provisional until L3). Whether any task-completion score is *correct* is unmeasured (L3).
- **No human agreement.** The P0 labels were written by Claude (owner override); L3 (blind owner labels)
  is not run.
- **No dedup validation on real traces.** L4 and L4c failed on synthetic data; L4b passed only on
  synthetic data with a designer leak.
- **L5 and L5b are deterministic by construction.** They show the gate's mechanics, not its behaviour
  with an LLM judge or a non-deterministic agent; the flake policy was never exercised.
- **Unmeasured:** L2 (Nexus scripted workload) and L3 (blind labels). The Action test here uses a
  synthetic fixture.
- **Owner implementation fixes are integrated.** The 12 previously failing review cases are covered by the
  integrated schema and authentication fixes.
- **No deletion or retention.** Ledger has no built-in content deletion or retention policy; operators must
  manage stored data themselves.
- **No production traffic** anywhere in these numbers.
- With content storage off (the default), the gate only sees what metadata shows: L5c caught 1 of 5 injected
  regression kinds (path_loop), on a deterministic agent with a simulated reviewer supplying the replay input.

## Non-goals

- **Not an observability tool.** Langfuse and Phoenix own tracing; Ledger adapts to their output.
- **No score-trend dashboard.** The only UI is the promotion review queue.
- **No JWT/RBAC/multi-tenancy/SSO.** Per-project API keys only.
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
| `src/ledger/client.py`, `cli.py`, `github.py`, `adapters/`, `workload.py` | client, CLI, Action output, adapters, workload runner |
| `src/ledger/examples/seeded_agent.py` | deterministic agent with 5 switchable regressions (synthetic) |
| `src/ledger/bench/` | L4/L4b/L4c, L5/L5b/L5c, L7 and load harnesses |
| `migrations/` | Alembic, raw SQL only |
| `web/` | the review queue (React + TypeScript) |
| `deploy/` | Helm chart, Terraform local environment (kind, Argo CD, Prometheus, Grafana), Argo CD Application, Grafana dashboard |
| `docs/adr/` | decisions; 009+ are provisional until measured |
| `probe/` | the P0 judge probe (separate, frozen); `probe/v3/` is the L1b follow-up |

Modules marked `OWNER-REWRITE` (trace identity, the trace schema, ingest, the queue claim, the scorer
interface) are drafts written against acceptance tests that are the source of truth.

Licensed under Apache-2.0.
