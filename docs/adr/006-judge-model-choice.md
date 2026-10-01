> Copied verbatim from the owner's vault (`Ledger - Decisions.md`) on 2026-09-30. The vault is the source of truth.
> 2026-10-01: a **Proposed** draft from the P0 v2 measurements is added below the original text. The owner accepts,
> changes or rejects it and updates the vault; nothing here is decided until then.

## ADR-006 — Judge model choice

**Status: Accepted (owner decision 2026-10-01: the draft below, as drafted).** Decided by the P0 probe, on measured σ and cost, not preference. Candidates, **compared side by side in P0**: a free/cheap API tier (limits unverified) and a local ~8B Q4 model on the 6 GB card. Chosen on measured σ, agreement with the owner's blind P0 labels, and cost. Constraints: judge ≠ the agent's own model where possible (self-preference bias); the interface stays pluggable; the prompt must not leak model-specific assumptions (open question below).

---

## Proposed draft (2026-10-01, from P0 v2) — Status: **Accepted** (owner decision 2026-10-01, as drafted)

Evidence: `probe/results/report.md` (P0 v2, frozen 2026-09-30T20:45:11Z, commit 6e182fb; report commit a5e5a1d),
`docs/results/p0-v1-v2-local-replicate.json`, and the L1 rows in `docs/results-ledger.md`.

### What was measured

Pre-registered rule: judge verdict = worst of {σ_A, pooled σ_B} × {task_completion, groundedness};
PASS ≤ 0.10 < AMBER ≤ 0.25 < FIRE; INVALID if parse failures > 10%.

| | Local: `ledger-judge-qwen3-4b-8k` | Comparator: Groq `openai/gpt-oss-120b` |
|---|---|---|
| Model | Qwen3 4B instruct 2507, Q4_K_M, Ollama 0.34.4, 8k context | gpt-oss-120b, Groq free tier, json_schema strict, reasoning_effort low |
| Turns | 15 (8 owner-usage, 7 synthetic) | **7 synthetic only** (free-tier data terms) |
| task_completion σ_A / σ_B | 0.000 / **0.305** → FIRE | 0.048 / 0.171 → AMBER |
| groundedness σ_A / σ_B | 0.000 / 0.098 → PASS | 0.000 / 0.067 → PASS |
| **Judge verdict** | **FIRE** | **AMBER** |
| Same 7 turns (common subset) | TC σ_B 0.352 FIRE; GR 0.070 PASS | TC σ_B 0.171 AMBER; GR 0.067 PASS |
| Verdict-flip rate A / B (TC) | 0.000 / 0.533 | 0.143 / 0.429 |
| Where the noise comes from (TC) | prompt wording: σ_B between paraphrases 0.356, within 0.006 | both: between 0.132, within 0.087 |
| Parse failures / truncations | 0/660 / 0 | 0/308 / 0 |
| Replicate | v1 run of the same judge: TC σ_B 0.291 FIRE, GR 0.097 PASS | none |
| Agreement (**Claude-labels vs judge, not human**) | TC accuracy 0.933, κ 0.634; GR accuracy 1.000, κ 1.000 (n = 15) | accuracy 1.000 on 7 turns; κ undefined (all labels true) |

### Cost / VRAM / wall-clock tally (measured unless marked)

| | Local 4B | Groq gpt-oss-120b |
|---|---|---|
| Calls / wall-clock | 660 calls in 955 s (≈ 41 calls/min; per-call p50 1.20 s, p95 1.59 s) | 308 calls in 1,347 s (≈ 13.7 calls/min; per-call p50 0.72 s, p95 1.53 s; paced by the 8,000 tokens/min limit) |
| Tokens | 328,020 prompt + 46,821 completion | 178,988 prompt + 38,676 completion, of which 21,165 reasoning (counted inside completion; total = prompt + completion exactly) |
| Money | $0 marginal; electricity not measured | $0 on the free tier; paid price UNVERIFIED (no price in config) |
| Hardware | NVIDIA GeForce RTX 4050 Laptop GPU, 6,141 MiB: load raised GPU memory by 3,785 MiB (weights 2,381 MiB + 8k KV cache/runtime); peak whole-GPU use 4,678 MiB; 100% on GPU | none locally; self-hosting 120B needs roughly an 80 GB GPU (UNVERIFIED here) |
| Rate limits | none | 8,000 tokens/min, 1,000 requests (per `x-ratelimit-*` headers) |

History: the vault named a local ~8B; `qwen3:8b` spilled on this card (27/37 layers on GPU), so the 4B was
measured instead. The first API comparator (Gemini free tier) could not finish (20 requests/day); v1 was archived
unread (`probe/archive_v1/`).

### Decision (a), proposed: the default judge a self-hosting user can run

- **Groundedness:** the local 4B, as measured (PASS, σ_B 0.098 / 0.097 across two runs, just under the 0.10 target).
  Hardware: a GPU with at least ≈ 4 GB of free VRAM (measured load delta 3,785 MiB on a 6 GB card). CPU-only and
  smaller GPUs: UNMEASURED.
- **Task completion:** **no default LLM judge from this probe.** The local 4B FIREs, and the FIRE replicates
  (σ_B 0.305 and 0.291). Its σ_A is 0, so this is not sampling noise: the verdict depends on which paraphrase of the
  prompt is used, and flips on 53% of turns across paraphrases. Pre-registered consequence (L1 kill threshold): G1,
  redesign task_completion scoring before relying on it. Until then, a project that enables the task_completion LLM
  scorer uses a judge it configures itself, and the README states that no measured default exists.
- The interface stays pluggable (`LEDGER_JUDGE_*`); nothing here hard-codes a model.

### Decision (b), proposed: the P0 comparator

- `openai/gpt-oss-120b` on the Groq free tier is **a measurement instrument only**, not a shipped default: it saw
  7 synthetic turns; its task_completion is AMBER (σ_B 0.171), not PASS; Groq's data terms are UNVERIFIED; and it
  cannot be self-hosted on the target hardware.
- What it shows: a much larger model lowers task_completion σ_B (0.171 against the local 0.352 on the same 7
  turns) but does not reach the 0.10 target, so model size alone does not fix the task_completion prompt sensitivity
  seen here.

### CI (L6)

Neither judge is shown to meet the L6 target (< 5 min for the suite). Groq free tier: 8,000 tokens/min is about
11 calls/min at these prompt sizes (13.7 calls/min measured over this run), so 50 cases × k = 3 would take about
11–14 minutes (estimate). The local 4B on a GPU-less CI runner: UNMEASURED.

### What this does NOT show

15 turns (7 with no retrieved context), 15 labels written by Claude (owner override), not the owner; one local 4B
judge; the comparator on 7 synthetic turns only; 2 of 4 scorers probed (the programmatic ones are σ = 0 by
construction); one shipping temperature (0.3); no production traffic. The agreement numbers are AI-vs-AI.
