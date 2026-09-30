# Ledger

Turning production traces into an eval dataset is not new: Langfuse, Braintrust, LangSmith, MLflow,
Phoenix, Weave and Opik all let you add a trace to a dataset, LangSmith does it automatically by rule,
and Langfuse, Promptfoo and Braintrust run CI jobs that fail on regressions. Ledger is a self-hostable
service that makes that loop **trustworthy**: every turn is scored with a rationale and a confidence
flag, low scores become candidate regression cases that a **human must approve with a written expected
behaviour** (audited), and a CI gate blocks merges that reintroduce a promoted failure — while Ledger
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
| Dedup failing traces into distinct cases before promotion | Clustering for human review exists (Braintrust, LangSmith, MLflow); case-level dedup not found | Candidate — **UNVERIFIED**, and Ledger's own baseline failed its bar (L4 below) |
| Judge reliability published and used as a gate | Not found in the tools checked | Candidate — **UNVERIFIED**; Ledger's judge measurements (L1, L3) are not run yet |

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
scorers do not run, case snapshots carry no question or answer, and a promoted case cannot be re-run by
the gate (it is reported as unrunnable, exit 2). The test projects and the seeded-failure example agent
opt in explicitly.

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

Review and gate:

```bash
ledger pending                         # or open http://127.0.0.1:8080/ui/
ledger promote 12 --expected "One search call, then answer from the result" --reason "loops on search"
ledger run --agent my_agent.entry:answer         # the gate; --agent-url for an HTTP agent
ledger diff 41 42                                # what changed between two gate runs
```

In GitHub Actions: `uses: <owner>/ledger@<ref>` (see `action.yml` and `docs/examples/ledger-gate.yml`);
failing cases are named in the check with the expected behaviour they broke.

## Measurements

Only numbers from real runs, with their conditions, are recorded — in
[`docs/results-ledger.md`](docs/results-ledger.md), whose targets and kill thresholds were copied from the
design before any number existed and are never edited. Current status:

| Row | What | Status |
|---|---|---|
| L1 | Judge noise (σ) at shipping temperature | not run: owner, real judges (P0 G1 verdict and ADR-006 pending) |
| L2 | ≥ 200 turns from a scripted Nexus workload | not run: owner (runner ships with a synthetic workload) |
| L3 | Scorer vs blind hand labels (ρ, κ) | not run: owner labels |
| L4 | Dedup precision on a labelled pair set | **measured: structural baseline P 49.3%, R 100% — below the 70% kill threshold**; folding is therefore off by default (ADR-017); embedding challenger not measured (no local embedding model) |
| L5 | Injected regressions caught (5 kinds) | **measured: 5/5** (suite built from the same kinds; deterministic agent and judge) |
| L5b | False-block rate on an unchanged agent (20 runs) | **measured: 0/20** — certain by construction here (deterministic agent and judge); the real test is the owner's |
| L6 | CI wall-clock | not run: owner, needs real CI |
| Load | Ingest and scoring throughput (no target) | **measured: 67.2 req/s (201.5 turns/s), p50 224 ms, p95 279 ms; scoring 70 jobs/s** on the compose defaults, hardware in the ledger |
| L7 | Worker crash mid-batch, 100 trials | **measured: 0 lost / 0 double-scored** (2000 turns, 98 kills mid-job) |

L4, L5 and L5b use the synthetic workload, the deterministic seeded-failure agent and a deterministic
reference judge; L7 uses a fake judge. None of them says anything about an LLM judge's quality.
The writeup: [`docs/writeup.md`](docs/writeup.md).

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
| `src/ledger/bench/` | L4, L5/L5b, L7 and load harnesses |
| `migrations/` | Alembic, raw SQL only |
| `web/` | the review queue (React + TypeScript) |
| `docs/adr/` | decisions; 009+ are provisional until measured |
| `probe/` | the P0 judge probe (separate, frozen) |

Modules marked `OWNER-REWRITE` (trace identity, the trace schema, ingest, the queue claim, the scorer
interface) are drafts written against acceptance tests that are the source of truth.

Licensed under Apache-2.0.
