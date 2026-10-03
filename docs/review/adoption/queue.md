# queue.py — what it must guarantee

Run 6 Task 3 adoption aid (Claude, 2026-10-04). No code was changed to write it. Line numbers cite
**branch `draft/owner-fixes` at 7ef29a9 (run 7, final)** (the version you adopt); for identity.py, queue.py,
api/ingest.py, worker.py and scoring.py the branch and `main` are identical. Answers are in the matching
`*.ANSWERS.md`: read those only after you have tried the questions.

## Guarantees and why

The Postgres job queue (ADR-007, ADR-011) turns "a turn was ingested" into "every enabled scorer scored it exactly
once", across crashing, pausing and racing workers:

- **Every job is eventually done or dead.** Nothing is lost when a worker dies mid-job: a lease expires after the
  visibility timeout and the job becomes claimable again, up to its attempt cap; then it is dead with its error kept.
- **No job is processed to completion twice.** A claim is a lease fenced by (worker name, attempt count); complete,
  fail and dead only succeed for the current holder, and the score write sits in the same transaction as complete.
- **Concurrency without blocking.** Claimers skip rows locked by others instead of waiting.
- **Bounded retries with backoff.** Failed jobs return after an exponentially growing delay; at the cap they die.
  A job that cannot be scored (NotScorable) dies at once.
- **Claim and reap never overlap.** A final-attempt job whose lease expired is reaped to dead, never reclaimed.
- **One clock.** All times are the database's `now()`, never a worker's.
- **Idempotent enqueue.** One job per (turn, scorer), however often ingest or a replay asks.

## Cold questions (contract sheet 4.4)

- C1. Why SKIP LOCKED and not plain FOR UPDATE? What happens to throughput and to fairness?
- C2. A worker is paused for 400 s mid-job and then resumes. Trace every state change and explain why no second score appears.
- C3. Why must reap and claim never select the same row?
- C4. What does the attempt count protect against that the worker name alone does not?
- C5. L7 killed 98 workers mid-job with 0 lost and 0 double-scored. Which three properties of this module made that true?

## Harder questions (from the code and tests)

- H1. **SKIP LOCKED claim.** `CLAIM_SQL` selects the candidate in a CTE with `LIMIT 1 FOR UPDATE SKIP LOCKED` and
  updates it in the outer statement. Why is the lease committed immediately in its own transaction, and what would go
  wrong if the claim stayed open while the scorer ran?
- H2. **Lease expiry.** Write the exact condition under which a `running` job becomes claimable again. What happens
  to `attempts`, `locked_by` and `locked_at` on reclaim, and which later call by the old worker fails, with what?
- H3. **Double-score prevention.** The stale worker's handler already returned a score. Name the three independent
  guards between that score and the `scores` table, with the line for each.
- H4. With `retry_backoff_s = 5` and `max_attempts = 5`, list the delays between attempts, and say what a
  `max_attempts` of 0 would do if the database allowed it.
- H5. The backlog that drives ingest saturation counts `queued` and `running` rows. Why does a crashed worker's
  final-attempt job keep counting toward saturation, and what removes it?
