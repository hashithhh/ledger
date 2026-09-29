> Copied verbatim from the owner's vault (`Ledger - Decisions.md`) on 2026-09-30. The vault is the source of truth.

## ADR-007 — Postgres-backed queue, not Redis/Celery

**Decision.** Jobs live in a Postgres table; workers claim with `SELECT … FOR UPDATE SKIP LOCKED`, with a visibility timeout and capped retries.

**Rationale.** One datastore, transactional enqueue-with-ingest (no dual-write), and crash semantics are testable — L7 (`kill -9` mid-batch, 100 trials, 0 lost / 0 double-scored) is only a meaningful claim if the queue is something Ledger owns.

**Consequences.** Lower throughput ceiling than a broker; reported, not hidden. Polling cost.

**Revisit if.** The load test shows the queue, not the judge, is the bottleneck.
