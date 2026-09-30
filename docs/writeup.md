# Ledger: what was built, and what the measurements say

*2026-09-30. Every number here comes from a real run recorded in [`results-ledger.md`](results-ledger.md)
with its conditions; nothing is estimated. Rows the build could not run are listed as not measured.*

## What was built

A self-hostable service (FastAPI, Postgres, one Docker image, `docker compose up`) that:

- ingests agent traces idempotently (`turn_id = hash(project, trace_id, turn_index)`; replays return the
  same body; conflicting payloads are 409; the ingest refuses with 429 when the scoring backlog is full);
- scores every turn from a Postgres job queue (`FOR UPDATE SKIP LOCKED`, leases with fencing, capped
  retries, dead-letter) with four scorers that always return a value, a rationale and a confidence flag;
- turns scores below a threshold into candidate regression cases with a snapshot, a draft expected
  behaviour and a structural signature;
- makes a human promote each case with a written expected behaviour and a reason, in a small React
  review queue or the CLI, and records every decision in an append-only audit log;
- re-runs the promoted suite against the agent in CI (`ledger run`, a GitHub composite Action) under a
  flake policy and exits 0 (pass), 1 (regression) or 2 (judge/infra failure).

Around it: a Python client with a non-blocking `@trace` decorator, an OTel GenAI adapter (semconv pinned
and marked where unverified), a read-only Nexus adapter, a scripted-workload runner, a deterministic
seeded-failure agent, and harnesses for the measurements below. Trace content is stored only when a
project opts in (the default stores metadata only).

## Measurements

| Row | Result | Verdict | Conditions that limit what it says |
|---|---|---|---|
| **L7** worker crash | **0 lost / 0 double-scored** over 100 trials, 2000 turns; 98 kills landed mid-job, 98 jobs reclaimed | PASS (target 0 / 0) | fake judge; Windows TerminateProcess as the kill; visibility timeout 2 s |
| **L4** dedup | structural signature: **precision 49.3%, recall 100%** over 204 cases / 20706 pairs; per scorer 100% except task completion 32.7% | **FAIL — kill threshold (P < 70%) fired** | synthetic workload, one-tool agent, labels from injected ground truth, deterministic reference judge |
| L4 embedding challenger | — | NOT MEASURED | no local embedding model |
| **L5** injected regressions | **5/5 kinds caught**; the unchanged agent passed 204/204 | PASS (target 5/5) | suite built from the same five kinds; deterministic agent and reference judge; simulated reviewer |
| **L5b** false blocks | **0/20 (0%)** | PASS (target ≤ 5%) | deterministic agent and judge make 0% certain; the flake policy was never exercised |
| Load (no target) | ingest **67.2 req/s (201.5 turns/s), p50 224 ms, p95 279 ms**; scoring **70.0 jobs/s** | — | compose defaults: 1 API process, 1 worker, programmatic scorers only; Ryzen 7 7735HS, Docker 16 CPUs / 7.4 GiB; one run |
| L1 judge noise | — | NOT MEASURED | owner: needs the real judges (P0 G1 verdict and ADR-006 are still pending) |
| L2 Nexus workload | — | NOT MEASURED | owner: real documents; the runner ships with a synthetic workload |
| L3 scorer validity | — | NOT MEASURED | owner: blind hand labels |
| L6 CI wall-clock | — | NOT MEASURED | owner: needs real CI (no remote) |

### The gate that fired: L4

Structural dedup folds two failures when they fail the same scorer with the same tool trace and the same
normalised errors. On the seeded data that is exact for tool-call and path failures, but three different
bugs — a prompt change, degraded retrieval and a hallucination — all fail task completion after one
identical search call, so they collapse into one signature: 4 queue entries for 6 real failures. A false
fold hides a distinct failure from the reviewer, so automatic folding was switched off by default (ADR-017,
signatures are still recorded). The vault's own answer is the embedding challenger; it could not be run
here. The dataset is favourable to this failure mode (one tool, one call per turn); real agents with
richer tool traces may do better, but that is not measured.

### What L5 and L5b do not say

Both ran on a deterministic agent graded by a reference judge that knows the synthetic answers. L5 shows
the gate mechanics work end to end — suite frozen per run, re-invocation, re-scoring with the same scorer,
per-case verdicts, exit codes — and that a reintroduced known failure blocks. L5b's 0% is guaranteed by
that setup. Neither measures an LLM judge or a non-deterministic agent; that is where the flake policy
(3 attempts, 2 must pass) earns or loses its keep.

## Bugs the measurements and smoke tests found

- **Worker died on a database restart** (compose smoke): `docker compose stop db` killed the worker with
  exit 1. It now waits out outages with capped backoff.
- **Default config crashed the worker** (compose smoke): the default scorer needed a judge that was not
  configured. Compose now defaults to the programmatic scorers.
- **The crash harness was killing the wrong process** (first L7 smoke): on Windows a venv's `python.exe`
  is a launcher, so the harness never saw its victim hold a lease. Workers now run on the base
  interpreter, and a test asserts the spawned pid is the worker's.
- **Re-running a workload label never replayed** (workload tests): payloads carried per-run latency, so
  every re-run conflicted. Payloads are now deterministic; genuine conflicts are counted.
- **An API key could be passed on the command line by accident** (Nexus adapter tests): argparse accepted
  `--api-key` as an abbreviation of `--api-key-env`. Abbreviations are off in every CLI.

## Limits that stay true

- No number here involves a real LLM judge; the judge-reliability claim rests on L1 and L3, which are the
  owner's to run.
- All data is synthetic or a scripted workload; nothing is production traffic.
- Nexus attribution manifests carry no tool calls, so tool-call correctness cannot be measured on Nexus
  traces without a change inside Nexus (not made).
- Modules that carry the design's interview-bearing logic (trace identity, schema, ingest, queue claim,
  scorer interface) are drafts written against acceptance tests, to be rewritten by the owner.
