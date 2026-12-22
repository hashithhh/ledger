# ADR-023: The cost of a job must not grow with the finished history

**Status: accepted, 2026-12-22.** Corrects a wrong statement in ADR-010. Measured by H1 and H2
([method](../results/history-preregistration.md)).

## Problem

Finished jobs and scores are kept, so those tables only grow. Three queries that run all the time read
that history:

| Query | Runs | What it did |
|---|---|---|
| Claim the next job | every job, and every idle poll | Walked the primary key from job 1 and discarded every finished job |
| Backlog check at ingest | every new trace | Scanned the whole `jobs` table. ADR-010 says it used a partial index; it did not |
| Cold-start check | every score | Counted all earlier scores of the project to learn whether there were 30 |

Scoring N turns therefore cost on the order of N² row reads.

## Decision

1. **One partial index, `jobs_active (id, state) WHERE state IN ('queued', 'running')`**, replaces
   `jobs_claimable`. The claim looks for a queued job *or* a running job with an expired lease. The old
   indexes each covered one half, and Postgres cannot merge two indexes and keep the id order, so it used
   neither. The new index covers both halves in id order.
2. **The claim query does not change.** Its `OR` already implies the index's condition. The lease and
   fencing rules (ADR-011) stay exactly as they were, and L7 is run again to check that.
3. **The cold-start count stops at the minimum it is looking for.** Past that the answer cannot change.
4. **One worker process can score several jobs at once** (`LEDGER_WORKER_CONCURRENCY`, default 1). With
   an AI judge a worker spends nearly all its time waiting for a reply. Each thread claims under its own
   name, because the fence is (`locked_by`, `attempts`): two threads sharing a name could complete each
   other's job.

`tests/test_history_cost.py` reads the query plans on a table where finished jobs outnumber active
ones 1,000 to 1, so a change that brings the scan back fails the tests.

## Measured

With 1,000,000 finished jobs the 95th percentile claim fell from 179.6 ms to 1.14 ms, and one worker loop went
from 2.7 to 279 jobs/s, which is 90% of its speed with an empty table (H1 and H2, medians of three rounds,
[method](../results/history-preregistration.md), [all rounds](../results/history-2026-12-22/)).

## Alternatives

- **Delete or archive finished jobs.** It hides the problem and loses the record of what ran. Someone may
  still want it for disk space.
- **`UNION ALL` of two claims, one per index.** It works, but it changes the most delicate query in the
  project to get what an index gives for free.
- **Partition `jobs` by state.** Moving a row between partitions on every state change costs more than it
  saves at this size.

## Limits

- Index entries for jobs that just finished stay until vacuum. Autovacuum normally handles this; a long
  open transaction elsewhere in the same database would delay it.
- Jobs waiting for a retry delay sit at the front of the index and are skipped one by one. The number is
  bounded by the backlog limit.
- The cold-start check still reads more when a scorer is new to a project that already has many turns,
  until that scorer has written its first 30 scores.
