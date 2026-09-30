# ADR-014: Client retries and the tracer's bounded send queue

**Status: provisional, finalize after measurement** (unattended build, 2026-09-30).

## Decision

- `LedgerClient` retries **429, 500, 502, 503, 504 and network errors** only; every other 4xx is raised
  at once (a bad key or payload does not get better by retrying). Safe because `POST /v1/traces` is
  idempotent on `trace_id` (ADR-009): a retried request that had actually landed replays as 201.
- **Retry cap** `max_retries` = **4** (5 attempts). **Backoff** `backoff_s` × 2^attempt with
  `backoff_s` = **0.5 s**, capped at `max_backoff_s` = **10 s**: 0.5, 1, 2, 4 s. On 429 the server's
  `Retry-After` (5 s, ADR-010) is used instead, capped at the same 10 s.
- `Tracer` ships on one background thread through a **bounded queue of 1000 traces**. When it is full
  the trace is **dropped and counted** (`stats()["dropped"]`); the agent never blocks and never sees a
  Ledger error (send failures are counted as `failed` and logged).

## Why

- The agent's hot path must not depend on the eval service (vault original spec: "never blocks the
  agent's hot path"). Dropping under overload is visible (a counter), not silent.
- 5 attempts spanning ~7.5 s of backoff ride out a worker/API restart or a saturation burst
  (Retry-After 5 s) without holding a CI job for minutes.
- 1000 traces at the 5 MB body bound is a worst case of ~5 GB; typical traces are a few KB (~a few MB).
  The number is a guess until the load test (4.7) measures real trace sizes and ingest throughput.

## Finalize after

- 4.7 load test: sustained ingest rate vs. a tracer's production rate sets the queue size.
- Real traces: typical payload size bounds the queue's memory.
