# ADR-010: Ingest saturation rule (429 + reject counter)

**Status: provisional, finalize after measurement** (unattended build, 2026-09-30).

## Decision

Ingest is **bounded by the scoring backlog**: when the number of jobs in state `queued` or
`running` (all projects) is at or above `LEDGER_MAX_PENDING_JOBS` (default **10,000**), a POST of a
**new** trace gets `429 {"error": "saturated"}` with `Retry-After: 5`, writes nothing, and increments
the `ingest_rejected_saturated` counter (visible at `GET /v1/stats`).

A replay or conflict of an **existing** trace is still answered normally (`201` replay / `409`),
because it writes nothing and a client retrying a delivered trace must not be told to back off.

## Why

The vault asks for "429 + a drop/reject counter when saturated". The backlog is the resource that
actually saturates (scoring is slower than ingest, especially with an LLM judge), so it is the
thing to bound. Refusing at the door keeps the queue from growing without limit and tells clients
to retry, which at-least-once clients already do.

## Known limits

- **Soft bound.** The count and the insert are not one atomic step, so concurrent requests can
  overshoot the limit by at most (concurrent requests × turns per trace × scorers). Acceptable for
  a backpressure signal; not a hard quota.
- The count is `count(*)` over a partial index; revisit if the load test (4.7) shows it is costly.
  *Correction, 2026-12-22: no index covered both states, so it scanned the table. Fixed by ADR-023.*
- 10,000 and `Retry-After: 5` are guesses. Finalize from the load test and the worker's measured
  throughput.
