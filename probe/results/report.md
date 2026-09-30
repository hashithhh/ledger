# Ledger P0 — judge probe report

Generated 2026-09-30T21:24:15Z · inputs frozen 2026-09-30T20:45:11Z · FROZEN.json sha256 `a92b0a16e9f742c9…`

> **Scope:** 2 of 4 Ledger scorers (task_completion, groundedness). Tool-call correctness and path efficiency are programmatic (sigma = 0 by construction) and were not probed.

Turns: **15** · sources: owner-usage=8, synthetic=7 · shipping temperature: **0.3** · agent model: `llama-3.3-70b-versatile`

> [!danger] **Labels written by claude-opus-5.5 (owner override 2026-09-29), not the owner.** The agreement numbers are AI-vs-AI and are not evidence that the judge agrees with a human. σ and the G1 verdict do not use labels and are unaffected.

## Turns each judge saw

| Judge | Source filter | Turns | Turn ids (last 12 chars) |
|---|---|---|---|
| local | all turns | 15 | 6c49a75ba9a8, acc4b8d46e65, c3d787de2dd0, 15810d4a82a3, 4ace4080fa86, 4deab55aa51c, 9ba6b6843239, 4fb13dd15ce3, 7946d914f742, 957a39c50ca6, 5954053abd4b, 5b5cedfd6298, 6ae6002e1d41, c80f9e276ed6, d778e9e1417c |
| api | synthetic | 7 | 6c49a75ba9a8, 957a39c50ca6, 5954053abd4b, 5b5cedfd6298, 6ae6002e1d41, c80f9e276ed6, d778e9e1417c |

> [!warning] **The judges saw different turn sets.** Each judge's verdict below is on its own set. Compare judges like for like only in the *Common-subset comparison* section.

## G1 verdict (pre-registered)

Headline: mean per-turn σ_A. Co-equal check: mean per-turn pooled σ_B. Judge verdict = worst of both checks across both scorers (the gate). PASS ≤ 0.1 · AMBER ≤ 0.25 · FIRE > 0.25. INVALID if parse-failure rate > 0.1. σ uses ddof=1. Agreement with labels is report-only and never enters any verdict.

| Judge | Model | Turns | Constrained decoding | TC σ_A | TC σ_B | GR σ_A | GR σ_B | Parse fail | Truncated | σ band | **Verdict** |
|---|---|---|---|---|---|---|---|---|---|---|---|
| local | `ledger-judge-qwen3-4b-8k` | 15 | json_object | 0.000 | 0.305 | 0.000 | 0.098 | 0.000 | 0 | FIRE | **FIRE** |
| api | `openai/gpt-oss-120b` | 7 | json_schema | 0.048 | 0.171 | 0.000 | 0.067 | 0.000 | 0 | AMBER | **AMBER** |

Constrained decoding is as recorded on each call row (declared in config.yaml; `check` probes whether the server honours it). The parse-failure ceiling applies either way.

### Per-scorer verdicts (reported alongside the judge verdict)

| Judge | Scorer | σ_A | σ_B | Parse fail | σ band | Scorer verdict |
|---|---|---|---|---|---|---|
| local | task_completion | 0.000 | 0.305 | 0.000 | FIRE | **FIRE** |
| local | groundedness | 0.000 | 0.098 | 0.000 | PASS | **PASS** |
| api | task_completion | 0.048 | 0.171 | 0.000 | AMBER | **AMBER** |
| api | groundedness | 0.000 | 0.067 | 0.000 | PASS | **PASS** |

## Common-subset comparison (7 turns seen by every judge)

Every judge re-measured on the same 7 turns (6c49a75ba9a8, 957a39c50ca6, 5954053abd4b, 5b5cedfd6298, 6ae6002e1d41, c80f9e276ed6, d778e9e1417c). This is the like-for-like comparison; it does not replace each judge's pre-registered verdict above.

| Judge | Scorer | σ_A | σ_B | Parse fail | Scorer verdict |
|---|---|---|---|---|---|
| local | task_completion | 0.000 | 0.352 | 0.000 | **FIRE** |
| local | groundedness | 0.000 | 0.070 | 0.000 | **PASS** |
| local | **judge (worst-of)** | | | 0.000 | **FIRE** |
| api | task_completion | 0.048 | 0.171 | 0.000 | **AMBER** |
| api | groundedness | 0.000 | 0.067 | 0.000 | **PASS** |
| api | **judge (worst-of)** | | | 0.000 | **AMBER** |

## Judge `local` — `ledger-judge-qwen3-4b-8k`

| Metric | task_completion | groundedness |
|---|---|---|
| σ_A mean (headline) | 0.000 | 0.000 |
| σ_A median | 0.000 | 0.000 |
| σ_A p90 | 0.000 | 0.000 |
| σ_A max | 0.000 | 0.000 |
| fraction of turns σ_A > 0.25 | 0.000 | 0.000 |
| σ_B pooled mean (co-equal check) | 0.305 | 0.098 |
| σ_B between paraphrase means (prompt effect) | 0.356 | 0.115 |
| σ_B within paraphrase (sampling noise) | 0.006 | 0.000 |
| verdict-flip rate, condition A | 0.000 | 0.000 |
| verdict-flip rate, condition B | 0.533 | 0.200 |
| parse failures / calls | 0/330 | 0/330 |
| calls needing the parse retry | 0 | 0 |
| low_confidence rate | 0.009 | 0.003 |
| mean σ_A, turns with ≥ half of A runs low_confidence (n turns) | n/a (0) | n/a (0) |
| mean σ_A, the other turns | 0.000 | 0.000 |

### Agreement with blind labels — **early signal, not validation**

n = 15 turns, one labeller. Each scorer is compared with its own label: task_completion vs `task_completed`, groundedness vs `grounded` (definitions in LABELING.md). Predicted true = per-turn mean of condition A ≥ 0.5. Brackets: 95% percentile bootstrap CI (10000 resamples, seed 20260929). At this n the intervals are wide; this is an early signal, not validation.

> [!danger] **Labels written by claude-opus-5.5 (owner override 2026-09-29), not the owner.** The agreement numbers are AI-vs-AI and are not evidence that the judge agrees with a human. σ and the G1 verdict do not use labels and are unaffected.

| | task_completion | groundedness |
|---|---|---|
| label field | `task_completed` | `grounded` |
| labels = true | 14/15 | 12/15 |
| accuracy | 0.933 [0.800, 1.000] | 1.000 [1.000, 1.000] |
| Cohen's κ | 0.634 [0.000, 1.000] | 1.000 [1.000, 1.000] |
| Spearman ρ (mean score vs label) | 0.576 [0.410, 1.000] | 1.000 [1.000, 1.000] |

Bootstrap resamples where the statistic was undefined (dropped, not imputed): task_completion.cohen_kappa: 1154, task_completion.spearman_rho: 3548, groundedness.cohen_kappa: 357, groundedness.spearman_rho: 357

### Cost

- HTTP attempts: 660 · prompt tokens: 328020 · completion tokens: 46821 · attempts with no `usage` field: 0
- USD: UNVERIFIED: no price in config.yaml
- Summed call latency: 824.51 s · first call 2026-09-30T20:45:28Z · last call 2026-09-30T21:01:17Z
- finish_reason counts: {'stop': 660} · truncated (length): 0
- Largest prompt: 972 tokens · context_window: 8192 · attempts where prompt + max_tokens exceeds it (possible silent truncation): 0
- Peak GPU memory in use (whole GPU, sampled after each call): 4678 MiB
- Model name(s) reported by the server: `ledger-judge-qwen3-4b-8k`

## Judge `api` — `openai/gpt-oss-120b`

| Metric | task_completion | groundedness |
|---|---|---|
| σ_A mean (headline) | 0.048 | 0.000 |
| σ_A median | 0.000 | 0.000 |
| σ_A p90 | 0.135 | 0.000 |
| σ_A max | 0.337 | 0.000 |
| fraction of turns σ_A > 0.25 | 0.143 | 0.000 |
| σ_B pooled mean (co-equal check) | 0.171 | 0.067 |
| σ_B between paraphrase means (prompt effect) | 0.132 | 0.041 |
| σ_B within paraphrase (sampling noise) | 0.087 | 0.061 |
| verdict-flip rate, condition A | 0.143 | 0.000 |
| verdict-flip rate, condition B | 0.429 | 0.143 |
| parse failures / calls | 0/154 | 0/154 |
| calls needing the parse retry | 0 | 0 |
| low_confidence rate | 0.006 | 0.000 |
| mean σ_A, turns with ≥ half of A runs low_confidence (n turns) | n/a (0) | n/a (0) |
| mean σ_A, the other turns | 0.048 | 0.000 |

### Agreement with blind labels — **early signal, not validation**

n = 7 turns, one labeller. Each scorer is compared with its own label: task_completion vs `task_completed`, groundedness vs `grounded` (definitions in LABELING.md). Predicted true = per-turn mean of condition A ≥ 0.5. Brackets: 95% percentile bootstrap CI (10000 resamples, seed 20260929). At this n the intervals are wide; this is an early signal, not validation.

> [!danger] **Labels written by claude-opus-5.5 (owner override 2026-09-29), not the owner.** The agreement numbers are AI-vs-AI and are not evidence that the judge agrees with a human. σ and the G1 verdict do not use labels and are unaffected.

| | task_completion | groundedness |
|---|---|---|
| label field | `task_completed` | `grounded` |
| labels = true | 7/7 | 7/7 |
| accuracy | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] |
| Cohen's κ | n/a [n/a, n/a] | n/a [n/a, n/a] |
| Spearman ρ (mean score vs label) | n/a [n/a, n/a] | n/a [n/a, n/a] |

Bootstrap resamples where the statistic was undefined (dropped, not imputed): task_completion.cohen_kappa: 10000, task_completion.spearman_rho: 10000, groundedness.cohen_kappa: 10000, groundedness.spearman_rho: 10000

### Cost

- HTTP attempts: 308 · prompt tokens: 178988 · completion tokens: 38676 · attempts with no `usage` field: 0
- USD: UNVERIFIED: no price in config.yaml
- Summed call latency: 243.12 s · first call 2026-09-30T21:01:55Z · last call 2026-09-30T21:24:00Z
- finish_reason counts: {'stop': 308} · truncated (length): 0
- Largest prompt: 1042 tokens · context_window: None · attempts where prompt + max_tokens exceeds it (possible silent truncation): not checked (context_window unset)
- Peak GPU memory in use (whole GPU, sampled after each call): not sampled
- Model name(s) reported by the server: `openai/gpt-oss-120b`

## Limits

- Turn sources, as recorded in turns.jsonl: owner-usage=8, synthetic=7. None of this is production traffic.
- One labeller (claude-opus-5.5 (owner override 2026-09-29)), so there is no inter-annotator agreement. Labels were frozen before any judge output existed.
- n is small; per-turn σ from 10 runs is itself a noisy estimate.
- Choosing the judge (ADR-006) and deciding G1 are the owner's calls, not this script's.
