# L1 final design (fixed 2026-12-14, before any L3 score exists)

**Status:** fixed 2026-12-14 13:25Z. No L3 scorer output existed at this time. L2 was still running and no L3
label had been written. Claude proposed this design in the project thread at about 13:20Z. The owner replied
"your wish" at 13:25Z, delegating the choice. It is recorded here as the owner's decision, and it was made by
delegation, not by the owner choosing between options.

It fills the gaps listed under "Owner decisions needed before L1 final" in
[the L3/L1 final runbook](../runbooks/L3-L1-final.md). Every choice reuses what the repo already defines. Nothing
new is invented and no target changes.

| Decision | Fixed choice | Source in the repo |
|---|---|---|
| Turns and labels | Every turn the owner labels blind for L3 (≥ 50), with those labels. Agreement in the P0 report is report-only and does not replace L3 | runbook; ledger arithmetic "Phase 2 L1 = 50 × 4 × 10" |
| Judge | Local Ollama `ledger-judge-qwen3-4b-8k` only, temperature 0.3, the same judge as P0 and L1b. No Groq | ADR-006; L1b row |
| Repeats | Condition A: 10 canonical runs. Condition B: 3 paraphrases × 4 runs. This is the P0 v2 / L1b layout | P0 v2 and L1b rows |
| Scorers and arms | Original task_completion and groundedness, which are the arms the P0 runner supports. The decomposed arm is **not measured**, because the runner has no switch for it. The programmatic scorers have σ = 0 by construction and are not run | runbook §4–5; ADR-021 |
| Verdict rule | Ledger L1 row unchanged. Per scorer and for the judge, the statistic is the worse of mean σ_A and mean pooled σ_B. σ ≤ 0.10 PASS, 0.10 < σ ≤ 0.25 AMBER, σ > 0.25 FIRE (G1: redesign scoring). Parse failures above 10% make the run INVALID. The paraphrase-mean gap is reported but not gated (the 0.15 cap belongs to L1b's own pre-registration) | results-ledger.md L1 row; ADR-006 |
| Overlap and ordering | The same turns as L3. The probe root is frozen before the owner sees any L3 result. If that order is broken, the overlap is disclosed in the row | runbook "Never select turns using observed scores" |

Expected size: about 50 × 2 × (10 + 3 × 4) = 2,200 local calls, roughly 40–54 min at the measured 41–54.5 calls/min.
