# H1 and H2: does Ledger slow down as finished work piles up?

Written 2026-12-22, before the counted run. The harness (`src/ledger/bench/history.py`) is committed
with this file.

## Why

Three queries run for every job or every request: claiming a job, checking the backlog at ingest, and
the cold-start check. Query plans showed that all three read the finished history. Migration 0013 and
ADR-023 change that. This row measures whether the change works, on the old code and the new code.

## What was already seen

This is not a blind prediction. While looking for the cause I had seen, on one hand-made table with
1,000,000 finished jobs, the claim's plan go from 219 ms to 0.07 ms with the new index, and a dry run
of this harness with 20,000 finished jobs. Neither counts as a result.

## Method

- Old code: commit `7efa599`. New code: the commit that adds this file. The same harness file runs both.
- History sizes: 0, 100,000 and 1,000,000 finished jobs, each in a fresh database.
- Per size: 200 timings of each query, then one worker loop scoring 500 jobs (no judge).
- Three repetitions of each version, alternating old and new. The median of the three is reported, with
  the lowest and highest.
- PostgreSQL 16 in Docker with its default settings (`fsync` on), on one laptop.

## Targets

| Row | Target | Kill threshold |
|---|---|---|
| H1: 95th percentile time to claim a job, with 1,000,000 finished jobs | at most 5 ms, and at most twice the value with none | more than 20 ms |
| H2: jobs scored per second with 1,000,000 finished jobs, against none | at least 80% | under 50% |

The old code is measured for comparison and has no target. Whatever the numbers are, they go into the
results ledger.
