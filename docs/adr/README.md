# Architecture decision records

> Index copied verbatim from the vault on 2026-09-30. ADR-006 is **accepted** (owner decision 2026-10-01; see its file).
> ADRs 009+ are written in this repo during the build and are marked **provisional** where they must be finalized after measurement.


| ADR | Decision | Status |
|---|---|---|
| 001 | Human-in-loop promotion, not fully automatic | Accepted |
| 002 | Dedup by embedding similarity, not exact match | Accepted |
| 003 | Per-turn scoring, not just final-output | Accepted |
| 004 | Thin service (Postgres + API + review queue), not a CLI | Accepted 2026-09-29 |
| 005 | Promotion requires a human-supplied *expected behaviour* | Accepted 2026-09-29 |
| 006 | Judge model choice | **Accepted (owner, 2026-10-01)** |
| 007 | Postgres-backed queue, not Redis/Celery | Accepted 2026-09-29 |
| 008 | Claim prior art; wedge = gated promotion + dedup + published judge reliability | Accepted 2026-09-29 |
| 009 | Ingest idempotency (201 + replay header, 409 on conflict) and body/turn bounds | Provisional |
| 010 | Ingest saturation rule: 429 + Retry-After 5 s at 10,000 pending jobs | Provisional |
| 011 | Queue lease 300 s, 5 attempts, exponential backoff, dead-letter, worker DB-outage backoff | Provisional |
| 012 | Score identity = (turn, scorer, scorer_version); config-driven judge | Provisional |
| 013 | Trace content stored only on per-project opt-in | Provisional (owner kept it, 2026-09-30) |
| 014 | Client retries and the tracer's bounded send queue | Provisional |
| 015 | Cold-start guard: first 30 scores per (project, scorer) are low_confidence | Provisional |
| 016 | Case threshold: a score strictly below 0.5 proposes a candidate case | Provisional |
| 017 | Candidate dedup defaults to recording signatures only (after L4 fired) | Provisional — owner decides |
| 018 | Flake policy: 3 attempts per case, a majority (2 of 3) must pass | Provisional |
| 019 | Exit codes 0 pass / 1 regression / 2 judge-infra; a regression outranks an error | Provisional |
| 020 | Pin scorer versions in regression-run snapshots; mismatch is exit 2 | Implemented 2026-10-08 |
| 021 | Frozen L1b task completion as an explicit opt-in; default adoption awaits L3 | Implemented 2026-10-08 |
| 022 | Performance contracts in the promotion and regression flow | Approved 2026-10-16 |
| 023 | The cost of a job must not grow with the finished history | Accepted 2026-12-22 |
| 024 | API keys have a role: agent, ci, reviewer or full | Accepted 2026-12-22 |
| 025 | Stored content expires, and one conversation can be erased | Accepted 2026-12-22 |
| 026 | Tell repeats apart without storing arguments, and a way to upgrade a pinned scorer | Accepted 2026-12-22 |
| — | Apache-2.0 license | Accepted |
| — | Scope to evaluation, not observability | Accepted |
