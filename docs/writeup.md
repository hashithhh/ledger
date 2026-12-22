# Ledger: what was built, and what the measurements say

*2026-09-30, updated 2026-10-01 with the P0 judge probe and the dedup follow-ups; status lines corrected
2026-11-26 (`docs/archive/review/release-readiness-audit.md`) and 2026-12-14 (release scope: L2, L3 and L1 final in
progress; L5b, L6, L9 and L10 descoped); extended 2026-12-22 (H1, H2, L5d). Every number here
comes from a real run recorded in [`results-ledger.md`](results-ledger.md) with its conditions; nothing is
estimated. Rows that have not been run are listed as not measured.*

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
  flake policy and exits 0 (pass), 1 (regression) or 2 (judge/infra failure). The Action has run on GitHub
  against a synthetic three-case suite (CI runs 37824388429 and 37825307927); not against a real agent.

Around it: a Python client with a non-blocking `@trace` decorator, an OTel GenAI adapter (semconv pinned
and marked where unverified), a read-only Nexus adapter, a scripted-workload runner, a deterministic
seeded-failure agent, and harnesses for the measurements below. Trace content is stored only when a
project opts in, and it can expire after scoring or after a set time (ADR-025).

## Measurements

| Row | Result | Verdict | Conditions that limit what it says |
|---|---|---|---|
| **L7** worker crash | **0 lost / 0 double-scored** over 100 trials, 2000 turns; 98 kills landed mid-job, 98 jobs reclaimed | PASS (target 0 / 0) | fake judge; Windows TerminateProcess as the kill; visibility timeout 2 s; re-runs on 2026-10-01 and, on Linux with `SIGKILL` and a durable database, on 2026-12-22 gave the same |
| **L4** dedup | structural signature: **precision 49.3%, recall 100%** over 204 cases / 20706 pairs; per scorer 100% except task completion 32.7% | **FAIL — kill threshold (P < 70%) fired** | synthetic workload, one-tool agent, labels from injected ground truth, deterministic reference judge |
| **L4b** content-aware signature | **precision 100%, recall 100%** on a held-out test split (156 cases), one run | PASS (target P ≥ 90%) | synthetic; **designer leak**: the features were chosen after reading how the seeded agent injects each fault; dedup unvalidated on real traces, folding stays OFF |
| **L4c** embedding challenger | nomic-embed-text, τ 0.64: **precision 49.0%, recall 100%** | **FAIL — kill threshold fired** | same synthetic test split; τ chosen on train by F1; no better than the structural baseline |
| **L5** injected regressions | **5/5 kinds caught**; the unchanged agent passed 204/204 | PASS (target 5/5) | suite built from the same five kinds; deterministic agent and reference judge; simulated reviewer |
| **L5b** false blocks | — | NOT MEASURED (descoped 2026-12-04) | the stochastic 20-run campaign was cut; a 2026-09-30 fixture run gave 0/20, but a deterministic agent and judge make 0% certain, so it does not count as L5b |
| **H1, H2** cost of history | with 1,000,000 finished jobs: claim p95 **1.14 ms** (was 179.6), **279 jobs/s** (was 2.7) | PASS (targets ≤ 5 ms and ≤ 2×; ≥ 80% of the speed with none: 90%) | medians of three alternating rounds; one laptop; synthetic rows; no judge |
| **L5d** gate, content erased once scored | **5/5 kinds caught**, 0/20 false blocks, 0 of 16,952 turns held content at the end | PASS (targets 5/5, ≤ 5%, 0) | same deterministic agent, judge and simulated reviewer as L5 |
| **L5c** gate, metadata-only project | **1/5 kinds caught** (path_loop); 0/20 false blocks | **FAIL — kill threshold fired** (as predicted before the run) | content storage off (the default); programmatic scorers only; deterministic agent; simulated reviewer supplies the replay input |
| Load (no target) | ingest **67.2 req/s (201.5 turns/s), p50 224 ms, p95 279 ms**; scoring **70.0 jobs/s** | — | compose defaults: 1 API process, 1 worker, programmatic scorers only; Ryzen 7 7735HS, Docker 16 CPUs / 7.4 GiB; one run |
| **L1** judge noise, local Qwen3 4B | task completion **σ_B 0.305** (σ_A 0.000); groundedness σ_B 0.098 | **FIRE** (task completion); groundedness PASS | P0 v2: 15 turns (7 with no retrieved context); labels written by an AI assistant; a replicate run gave σ_B 0.291 |
| **L1** comparator, Groq gpt-oss-120b | task completion **σ_B 0.171** (σ_A 0.048); groundedness σ_B 0.067 | **AMBER** (task completion); groundedness PASS | 7 synthetic turns only (free-tier data terms); measurement only |
| **L1b** decomposed task completion, local Qwen3 4B | **σ_A 0.000, σ_B 0.041, paraphrase gap 0.017**; original prompts on the same turns σ_B 0.148, gap 0.183 (AMBER) | **PASS** (decomposed arm) | 30 synthetic templated turns, no labels; σ is noise, not correctness; PASS is weak evidence (PREREGISTRATION §9); Groq comparator incomplete (267/660), no verdict |
| **L8** performance-gate baseline | **B = 62.31 tok/s**, worse CV 0.108%, session spread 0.294% | PASS | one Ubuntu laptop, pinned Qwen3 4B on Ollama, five sessions over three days (`results/l8-result.md`) |
| **L2** Nexus workload | **209 distinct questions answered and ingested** of 220 asked (254 turns, 45 agent errors) | PASS (target ≥ 200) | frozen owner-written scripted workload, local Nexus on Groq free tier; closed at 209 by owner decision with 8 retries of earlier-errored questions not rerun; Path B turns carry no retrieved context or tool calls |
| **L3** scorer validity | not measured: no label pass was scored | **NOT MEASURED** (owner decision) | passes 1–2 all yes/yes (runner refused, needs ≥ 10 of each task-completion class); pass 3 entered in 66 s after the rule was known, not scored by owner choice |
| **L1 final** judge noise | **worst σ 0.130** (task completion σ_A 0.002 / pooled σ_B 0.130; groundedness 0.005 / 0.096), 0 parse failures in 3,520 calls | **AMBER** (task completion), PASS (groundedness) | local Qwen3 4B at 0.3 on 80 real Nexus turns; original scorers only; σ does not depend on the labels |
| L6 CI wall-clock | — | NOT MEASURED (descoped 2026-12-04) | |
| L9, L10 performance-gate detection and false blocks | — | NOT MEASURED (descoped 2026-12-04) | |

### The gate that fired: L4

Structural dedup folds two failures when they fail the same scorer with the same tool trace and the same
normalised errors. On the seeded data that is exact for tool-call and path failures, but three different
bugs — a prompt change, degraded retrieval and a hallucination — all fail task completion after one
identical search call, so they collapse into one signature: 4 queue entries for 6 real failures. A false
fold hides a distinct failure from the reviewer, so automatic folding was switched off by default (ADR-017,
signatures are still recorded). The planned alternative, comparing embeddings, was run afterwards
(L4c) and fired the same kill threshold (precision 49.0%). A content-aware signature (L4b) separated the
roots perfectly, but only on synthetic data whose fault patterns its designer had read, so it is not
evidence for real agents. The dataset is favourable to this failure mode (one tool, one call per turn);
real agents with richer tool traces may do better, but that is not measured.

### The judge gate that fired: L1

With real judges, the pre-registered L1 rule fired for the local judge on task completion. Its scores did
not vary between repeats of the same prompt (σ_A 0.000); they moved with the prompt's layout (mean score
0.567 to 0.992 across three paraphrases of the same rubric). Groundedness passed for both judges. The
larger comparator was AMBER on task completion, on 7 synthetic turns. A redesigned task-completion scorer
(yes/no checks, score computed by code) was pre-registered and frozen as L1b and then measured on 30 fresh
synthetic turns: on the local judge it PASSED the noise target (σ_A 0.000, σ_B 0.041, paraphrase gap 0.017), while
the original prompts on the same turns were AMBER (σ_B 0.148, gap 0.183). The same turns made the original prompts
look better than in P0 (FIRE there), so they are easier turns, and PASS is weak evidence; there are no labels, and σ
measures noise, not correctness. The Groq comparator did not finish (267 of 660 calls), so it has no verdict. The
pre-registered consequence (the decomposed scorer as the local default) is ADR-006a, accepted by the owner on
2026-11-26 and provisional until L3; Compose and the Helm chart default to it, the library default stays `original`.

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
- **Every job read the whole history** (review of query plans, December 2026): claiming a job walked past every
  finished one, although the design record said an index covered it. Nothing failed, because every earlier test
  used a small table. One partial index fixed it, and tests now read the query plans (ADR-023, H1 and H2).
- **The CI key could approve its own tests** (same review): the code checked for *a* key, not for which one. Keys
  now have roles, and a test sends every route a request from every role (ADR-024).
- **A tool's schema could make the worker call a URL** (same review): the JSON Schema library downloads a remote
  `$ref` unless told not to, and those schemas come from whoever holds the agent's key. The validator is now
  offline.
- **Four different searches looked like one search repeated** (same review): metadata-only projects dropped the
  arguments, so a good answer was reported as a failure. The comparison now happens on arrival (ADR-026).
- **An API key could be passed on the command line by accident** (Nexus adapter tests): argparse accepted
  `--api-key` as an abbreviation of `--api-key-env`. Abbreviations are off in every CLI that takes
  `--api-key-env`.

## Limits that stay true

- Only L1 and L1b used real LLM judges. Their agreement numbers are against labels written by an
  AI assistant, not a human; L3 (blind owner labels) was not measured (2026-12-15).
- All data is synthetic or a scripted workload; nothing is production traffic.
- Nexus attribution manifests carry no tool calls, so the adapter sends none and tool-call correctness is
  not measured on Nexus traces. A read-only join to the web client's stored tool calls is possible for
  UI-driven turns; it would cover only two fixed pipeline steps (`docs/archive/notes/nexus-tool-call-gap.md`).

## What is not shown

- That any task-completion judge is correct, or stable on real traces: the decomposed scorer met the noise target
  only on 30 synthetic turns with no labels (L1b); the original prompts fired in P0.
- That a judge agrees with a human: no owner labels exist yet (L3).
- That dedup works on real traces: L4 and L4c failed on synthetic data; L4b passed only with a designer leak.
- That the gate handles flaky judges or agents: L5 and the L5b fixture run are deterministic by construction,
  and the stochastic L5b was descoped.
- L3: not measured (owner decision; no label pass was scored). L1 final: AMBER (worst σ 0.130). L2 passed at 209/200 (2026-12-15). L5b, L6 (CI wall-clock), L9
  and L10: descoped, not measured. This repository's own CI runs; that is not L6.
