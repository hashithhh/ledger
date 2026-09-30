# ADR-015: Cold-start guard — the first 30 scores per (project, scorer) are low_confidence

**Status: provisional, finalize after measurement** (unattended build, 2026-09-30). Vault item 2.10:
"below a minimum sample count, scores are visibly `low_confidence`".

## Decision

- When a score is written, count the scores that scorer has already written in that project. While
  that count is below `LEDGER_COLD_START_MIN_SAMPLES` = **30**, the new score is stored with
  `low_confidence = true`, one sentence appended to its rationale ("Cold start: this project has N
  earlier <scorer> scores …") and `details.cold_start = {prior_scores, min_samples}`.
- The **value is never changed**; a score its scorer already flagged is left as is. `0` disables it.
- Counting happens inside the job-completing transaction; concurrent workers can each see the same
  count, so a few scores around the boundary may be flagged or not. The guard is a visibility aid,
  not a gate, so that imprecision is accepted.

## Why

- A threshold (3.1), a dedup signature (3.3) or a reviewer reading one number has no reference
  distribution for a new project; the flag makes that visible instead of letting early scores look
  as trustworthy as later ones.
- 30 is the usual rule-of-thumb sample size for a mean to settle. It is **not measured** for these
  scorers: L1 (judge noise) and L3 (agreement with hand labels) will say how many samples a stable
  per-project baseline actually needs.

## Finalize after

- L1 final and L3 (owner): replace 30 with a value derived from measured noise, or per scorer.
