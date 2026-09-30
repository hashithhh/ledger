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
