> Copied verbatim from the owner's vault (`Ledger - Decisions.md`) on 2026-09-30. The vault is the source of truth.

## ADR-004 — Thin service, not a CLI

**Decision.** Ledger is a service: FastAPI + Postgres (+ migrations) + a worker process + a React review queue, with a thin CLI/Action as clients. Drops: JWT/RBAC, Redis/Celery, score-trend dashboard, LangChain adapter, multi-tenancy.

**Context.** On 2026-09-22 Ledger became the SWE project of the 3+2 portfolio split. The 2026-08-29 plan was a SQLite-backed CLI that "ships the wedge, never builds the surface". Both cannot be true.

**Rationale.** A CLI over SQLite demonstrates no backend skill. But [[Nexus]] already shows auth/JWT/RBAC/FastAPI/Docker/CI-CD, so repeating them is padding. What Nexus does *not* show — schema/migration design, idempotent ingest, crash-safe async workers, integration testing, a load/crash test — is exactly what a trace pipeline needs anyway.

**Consequences.** More surface than the 4-phase CLI plan, and this portfolio's documented failure is specification outrunning building. Mitigations: judge probe (P0) **before** service code; S1 as a thin vertical slice; the four-phase cap and non-goals stay binding.

**Revisit if.** P0 fires G1 badly enough that the project becomes a scoring-research problem — then the service shrinks, not the measurement.
