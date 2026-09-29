> Copied verbatim from the owner's vault (`Ledger - Decisions.md`) on 2026-09-30. The vault is the source of truth.

## ADR-001 — Human-in-loop, not fully automatic promotion

**Decision.** A low-scoring turn becomes a *candidate* regression case. A human approves it with one click before it enters the permanent suite. Automation proposes; it never commits.

**Context.** The wedge is that the eval suite grows itself. The temptation is to close the loop entirely and auto-promote.

**Rationale.** Auto-promoting every low score would let judge noise or one-off flukes pollute the suite. A one-click approve keeps the loop fast — seconds, not a rewrite — while keeping a human as the final signal on "is this actually a regression."

**Consequences.** Requires a promotion queue UI and an audit log. Caps throughput at human review speed, which is the intended trade. Makes the suite defensible: every case in it was approved by someone.

**Revisit if.** Judge-noise variance measures low enough over a large sample that auto-promotion above a high-confidence threshold becomes safe — and even then, only as an opt-in.
