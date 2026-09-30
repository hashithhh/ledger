# ADR-016: Case threshold — a score strictly below 0.5 proposes a candidate case

**Status: provisional, finalize after measurement** (unattended build, 2026-09-30). Vault item 3.1:
"Low-score detection with a documented threshold (ADR)".

## Decision

- `LEDGER_CASE_THRESHOLD` = **0.5** for every scorer, overridable per scorer with
  `LEDGER_CASE_THRESHOLDS="groundedness=0.6,..."`. Values must be in (0, 1].
- A newly written score with `value < threshold` proposes one **pending** case for that
  (turn, scorer) (ADR-001: automation proposes, a human decides). The threshold in force is stored
  on the case, so a later change never rewrites history.
- Low-confidence scores (cold start, ADR-015, or flagged by the scorer) **do** propose: the reviewer
  sees the flag in the snapshot. Filtering them out would hide every failure of a new project.
- A re-scored or replayed job never proposes twice (UNIQUE (turn_id, scorer) on cases, and a case is
  only proposed when the score row was newly written).

## Why

- The P0 labels and the canonical prompts are pass/fail rubrics mapped to [0, 1]; 0.5 is the midpoint
  between a clear fail and a clear pass. Nothing has been measured that would place it elsewhere.
- Vault L3 reports Cohen's κ on pass/fail **at the case threshold**, so the threshold is the thing
  L3 validates.

## Finalize after

- L3 (owner): κ at 0.5 vs. alternatives; per-scorer thresholds if the scorers' score distributions
  differ (programmatic path efficiency is 1/n, so 0.5 already means "twice the expected steps").
- Review-queue volume on real traffic: a threshold that floods the queue is too high.
