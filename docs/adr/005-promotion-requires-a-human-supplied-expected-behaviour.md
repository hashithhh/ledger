> Copied verbatim from the owner's vault (`Ledger - Decisions.md`) on 2026-09-30. The vault is the source of truth.

## ADR-005 — Promotion requires a human-supplied expected behaviour

**Decision.** A candidate case cannot be promoted until a reviewer confirms or edits an *expected behaviour* (a one-line rubric, optionally a programmatic assertion). The field is pre-filled from the judge's failure rationale.

**Context.** [[Eval sets should be grown from production failures]] claims every failure "already has ground truth attached". It does not: a low-scoring trace shows something went wrong, not what right looks like — unless user feedback exists, and a scripted workload has none.

**Rationale.** Without it, a promoted case's pass criterion is "the same judge scores it higher next time", which makes the suite a noise detector chained to G1. A human-confirmed rubric plus, where possible, a programmatic check (right tool, schema-valid args) gives the gate something stable to test.

**Consequences.** Review takes longer than one click (ADR-001 said "one click"; that was optimistic — amended, not silently changed). Promotion throughput is the human's, as intended.

**Revisit if.** Real user feedback signals (thumbs, corrections) exist to pre-supply ground truth.
