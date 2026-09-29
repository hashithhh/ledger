# Architecture decision records

> Index copied verbatim from the vault on 2026-09-30. ADR-006 is **pending** (decided by P0) and is not written here.
> ADRs 009+ are written in this repo during the build and are marked **provisional** where they must be finalized after measurement.


| ADR | Decision | Status |
|---|---|---|
| 001 | Human-in-loop promotion, not fully automatic | Accepted |
| 002 | Dedup by embedding similarity, not exact match | Accepted |
| 003 | Per-turn scoring, not just final-output | Accepted |
| 004 | Thin service (Postgres + API + review queue), not a CLI | Accepted 2026-09-29 |
| 005 | Promotion requires a human-supplied *expected behaviour* | Accepted 2026-09-29 |
| 006 | Judge model choice | **Pending — decided by P0** |
| 007 | Postgres-backed queue, not Redis/Celery | Accepted 2026-09-29 |
| 008 | Claim prior art; wedge = gated promotion + dedup + published judge reliability | Accepted 2026-09-29 |
| — | Apache-2.0 license | Accepted |
| — | Scope to evaluation, not observability | Accepted |
