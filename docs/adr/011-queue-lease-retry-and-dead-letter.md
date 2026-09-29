# ADR-011: Queue lease (visibility timeout), retry cap, backoff, dead-letter

**Status: provisional, finalize after measurement** (unattended build, 2026-09-30).
Builds on ADR-007 (Postgres-backed queue). The claim query is owner-owned (vault 2.1 🧑).

## Decision

- **Claim** = `SELECT … FOR UPDATE SKIP LOCKED LIMIT 1` inside `UPDATE … RETURNING`, FIFO by id.
  A claim is a **lease**: `state='running'`, `locked_by`, `locked_at`, `attempts += 1`.
- **Fencing token** = (`locked_by`, `attempts`). `complete` and `fail` only succeed for the current
  lease holder; otherwise `LeaseLost` and the worker's result is discarded (its transaction rolls back).
- **Visibility timeout** `LEDGER_VISIBILITY_TIMEOUT_S` = **300 s**: a `running` job whose lease is
  older is re-claimable (the worker is presumed dead).
- **Retry cap** `LEDGER_MAX_ATTEMPTS` = **5**. A failed attempt goes back to `queued` with
  **exponential backoff** `LEDGER_RETRY_BACKOFF_S` × 2^(attempt−1) (base **5 s**: 5, 10, 20, 40 s).
- **Dead-letter**: a job that fails on its final attempt, or whose lease expires on its final attempt
  (`reap`), becomes `dead` with `last_error` kept. Dead jobs are never retried automatically.
- **Database outage** (connection lost, pool timeout): the worker does not exit; it waits with
  backoff `LEDGER_POLL_INTERVAL_S` × 2^n capped at `LEDGER_DB_RETRY_MAX_S` = **30 s** (1 s poll:
  2, 4, 8, 16, 30, 30 … s) and resumes. A job held when the connection dropped is re-claimed once
  its lease expires. Other exceptions in the loop are bugs and still crash the process.
- **Score writes are idempotent** on (turn_id, scorer, scorer_version) (ADR-012) and happen in the
  same transaction as `complete`, so a crash between scoring and completing cannot double-score.

## Why

- 300 s must exceed the slowest honest judge call (P0 measured a 113 s cold model load on the
  local judge) so live workers are not pre-empted; it bounds how long a crashed worker's job waits.
- Five attempts with doubling backoff rides out a judge restart or a short 5xx/429 burst without
  hammering a rate-limited API.
- 30 s caps how long a worker idles after Postgres returns, while keeping a restarting database
  from being hit every poll interval by every worker (found by the S1.8 compose smoke: a
  `docker compose stop db` used to kill the worker with exit 1).

## Finalize after

- L7 (worker-crash test) confirms zero lost / zero double-scored under these values.
- Real judge latency percentiles (P0 run) set the visibility timeout with margin.
