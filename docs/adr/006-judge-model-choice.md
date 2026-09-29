> Copied verbatim from the owner's vault (`Ledger - Decisions.md`) on 2026-09-30. The vault is the source of truth.

## ADR-006 — Judge model choice

**Status: pending.** Decided by the P0 probe, on measured σ and cost, not preference. Candidates, **compared side by side in P0**: a free/cheap API tier (limits unverified) and a local ~8B Q4 model on the 6 GB card. Chosen on measured σ, agreement with the owner's blind P0 labels, and cost. Constraints: judge ≠ the agent's own model where possible (self-preference bias); the interface stays pluggable; the prompt must not leak model-specific assumptions (open question below).
