# Results ledger — pre-registered

> Targets and kill thresholds below are copied **verbatim** from the vault (`Ledger - Master Progress`, "Results ledger — pre-registered") on 2026-09-30, **before any number exists in this repo**.
> This table is never edited. Measurements are appended as new rows in *Measurements* below; a changed target gets a new row (e.g. L1b), never an edit.

## Pre-registered targets (frozen)

| # | Measurement | Phase | Target | Kill threshold | Actual | Verdict |
|---|---|---|---|---|---|---|
| L1 | **Judge noise** — σ of one trace × 10 runs, **at shipping temperature** *and* across 3 prompt paraphrases (temp-0 repeats alone understate noise) | P0, 2 | σ ≤ 0.10 | **σ > 0.25 ⇒ G1, redesign scoring** | | |
| L2 | Turns ingested from Nexus **scripted workload** (~~"production traces"~~) | 1 | ≥ 200 | < 50 ⇒ dogfooding claim dropped | | |
| L3 | Scorer vs **your** blind hand labels (n=50): Spearman ρ **with 95% CI**, plus Cohen's κ on pass/fail at the case threshold | 2 | ρ ≥ 0.7 | ρ < 0.4 ⇒ scorer measures nothing | | |
| L4 | Dedup on a labelled pair set: **precision ≥ 90% and recall reported**; structural-signature baseline vs embedding challenger | 3 | P ≥ 90% | P < 70% | | |
| L5 | Suite catches injected regressions — **5 different kinds** (prompt change, tool-schema break, retrieval degrade, …) | 4 | 5/5 | < 5/5 ⇒ the gate is decorative | | |
| L5b | **False-block rate** — gate on an *unchanged* agent, 20 CI runs | 4 | ≤ 5% | > 20% ⇒ G3, nobody keeps it enabled | | |
| L6 | CI wall-clock on the suite | 4 | < 5 min | > 15 min | | |
| L7 | **Worker-crash test** — `kill -9` mid-batch, 100 trials: turns lost / turns double-scored | 4 | 0 / 0 | any ⇒ queue semantics wrong | | |

Also reported, **no target set** (a target with no baseline is a guess): ingest throughput and p50/p95 latency, hardware named.

> **Arithmetic:** P0 = 20 turns × 4 scorers × 10 runs = **800 judge calls**. Phase 2 L1 = 50 × 4 × 10 = **2,000**. L3 = 50 × 4 = **200**. Fine on a free/cheap tier *if one exists* — **unverified, check limits in P0.1** — or on a local ~8B Q4 model (fits the 6 GB card, but is a weaker and probably noisier judge; P0 finds out).
> **On L3's n:** at a true ρ of 0.7, n=50 gives a 95% CI of roughly **0.52–0.82** (Fisher z). "≥ 0.7" is a point estimate, not a proof; report the interval.

> [!danger] The Crucible C4 lesson applies to L3 verbatim
> Crucible's C4 was registered as "scored by Hashith" and was scored by Claude — disclosed, but a gap.
> L3's hand labels are the same trap. **You label all 50, blind, before any scorer output is opened.**
> One labeller means no inter-annotator agreement; publish that limit rather than hide it.

## Measurements (append-only)

Only values from real runs. Each row names the run's conditions (fake/deterministic vs real judge, hardware, commit). NOT MEASURED rows state why.

| Date | Row | Value | Conditions | Commit | Evidence |
|---|---|---|---|---|---|
| 2026-09-30 | L7 | **0 lost / 0 double-scored** over 100 trials (2000 turns); verdict vs target 0 / 0: PASS. 98/100 kills landed while the victim held a lease; 98 jobs reclaimed; 0 dead-lettered; 2070 judge calls (70 repeated by reclaim) | FAKE judge (HTTP, 50-150 ms/call); real Postgres 16 (Docker `ledger-test-pg`, fsync=off, tmpfs); 2 real `ledger.worker` processes per trial, victim killed with `Popen.kill()` = TerminateProcess on Windows 11 (the SIGKILL equivalent: no handler, no `finally`); replacement worker started; visibility timeout 2 s (production 300 s); batch 20; seed 1; AMD Ryzen 7 7735HS, 16 logical CPUs; 401.6 s | a0dcddc | `docs/results/l7-2026-09-30.json` (per-trial), database `ledger_l7_6872746715` |
| 2026-09-30 | L4 | Structural-signature baseline: **precision 49.3% (3366 / 6834 predicted pairs), recall 100% (3366 / 3366)** over 204 cases, 20706 pairs; verdict vs target P >= 90%: FAIL, kill threshold P < 70%: **fires**. Per scorer: tool_call_correctness, path_efficiency, groundedness P = R = 100%; task_completion P = 32.7% (three different root causes share one signature). Queue after fold: 4 cases for 6 true distinct failures | SYNTHETIC helpdesk workload; labels from seeded-agent ground truth (same injected kind + same failing scorer), not hand labels; 5 kinds x 34 affected questions (nominal rate 0.25 -> 34/208 by deterministic id hash); task_completion and groundedness graded by a DETERMINISTIC reference judge (oracle on the synthetic answers), programmatic scorers real; one agent with one tool, so tool traces carry little signal; real Postgres 16; 94.5 s | 1918cf3 | `docs/results/l4-2026-09-30.json`, database `ledger_l7_43366189c8` |
| 2026-09-30 | L4 (embedding challenger) | **NOT MEASURED** | no local embedding model (Ollama has only chat models: ledger-judge-qwen3-4b-8k, qwen3:4b-instruct-2507, qwen3:8b); pulling one needs network beyond package installs and judge endpoints | 1918cf3 | `docs/results/l4-2026-09-30.json` (`embedding_challenger`) |
| 2026-09-30 | L5 | **5/5 injected regression kinds caught** (prompt_change, tool_schema_break, retrieval_degrade, hallucination, path_loop: every gate run `regressed`, exit 1); baseline gate run on the unchanged agent `passed` 204/204; verdict vs target 5/5: PASS. Caveat: the suite was built from the same five kinds, so this shows the gate catches a reintroduced known failure, not a novel one | SYNTHETIC helpdesk workload; seeded-failure agent (deterministic, no LLM); task_completion and groundedness graded by the DETERMINISTIC reference judge (oracle), programmatic scorers real; suite = 204 cases promoted by a SIMULATED reviewer (every proposed case, draft as expected behaviour) from production runs of the same 5 kinds (nominal rate 0.25 -> 34 questions per kind); gate = ledger.cli.execute_run in process, flake policy k=3, min_passes=2; real Postgres 16 (ledger-test-pg); 787 s for suite build + 26 gate runs | 4dcb245 | `docs/results/l5-2026-09-30.json`, database `ledger_l7_44b6e2a230` |
| 2026-09-30 | L5b | **0/20 false blocks (0%)** on the unchanged agent; verdict vs target <= 5%: PASS. Caveat: agent and judge are deterministic, so 0% is guaranteed by construction here and says nothing about flakiness; the flake policy (ADR-018) was not exercised. L5b on a non-deterministic agent with a real judge = owner | SYNTHETIC helpdesk workload; seeded-failure agent (deterministic, no LLM); task_completion and groundedness graded by the DETERMINISTIC reference judge (oracle), programmatic scorers real; suite = 204 cases promoted by a SIMULATED reviewer (every proposed case, draft as expected behaviour) from production runs of the same 5 kinds (nominal rate 0.25 -> 34 questions per kind); gate = ledger.cli.execute_run in process, flake policy k=3, min_passes=2; real Postgres 16 (ledger-test-pg); 787 s for suite build + 26 gate runs | 4dcb245 | `docs/results/l5-2026-09-30.json` |
| 2026-09-30 | Load (4.7, no vault target) | Ingest: 1500 traces x 3 turns, 16 client threads, **67.2 req/s (201.5 turns/s), latency p50 224 ms / p95 279 ms / p99 945 ms / max 1273 ms**, 1500/1500 created, 0 x 429, 0 errors. Scoring: 9000 jobs drained **128.5 s from ingest start = 70.0 jobs/s**, 0 dead | `docker compose up` stack: 1 uvicorn API process, 1 worker process, programmatic scorers only (tool_call_correctness, path_efficiency; no judge), Postgres 16-alpine default config on a named volume; SYNTHETIC traces; load client on the same host; AMD Ryzen 7 7735HS (8C/16T), 15.3 GB RAM, Windows 11, Docker Desktop 29.8.1 (WSL2) with 16 CPUs / 7.4 GiB; no retries; single run | 4dcb245 (image built from the working tree at eb6abdb) | `docs/results/load-2026-09-30.json` |

## Pre-registered targets added later (append-only; the original table above is untouched)

| # | Measurement | Phase | Target | Kill threshold | Pre-registered |
|---|---|---|---|---|---|
| L4b | Dedup redesign: content-aware structural signature (S1/S2, tuned on a train split only), pairwise P/R on a **new** held-out test split (new seeds), run once. Design, seeds, grid and selection rule: `docs/results/l4b-preregistration.md` | 3 | P ≥ 90% (R reported; R < 50% = FAIL, degenerate) | P < 70% | 2026-10-01, before the pair set was built |
| L4c | Dedup embedding challenger (local Ollama embedding model, cosine ≥ τ tuned on train), same test split, run once | 3 | P ≥ 90% (same R guard) | P < 70% | 2026-10-01, before the model was pulled |
