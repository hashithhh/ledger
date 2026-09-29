> Copied verbatim from the owner's vault (`Ledger - Decisions.md`) on 2026-09-30. The vault is the source of truth.

## ADR-003 — Per-turn scoring, not just final-output

**Decision.** Score every turn in a trace independently, not just the final answer.

**Context.** Existing eval tools score the end-to-end output. Agents are multi-step.

**Rationale.** Agents fail in ways pass/fail tests miss — multi-step reasoning errors, and wrong logic behind a coincidentally correct final answer. Scoring only the final output misses exactly the failures that matter most in multi-step agents.

**Consequences.** Scoring cost scales with trace length, not trace count — the load test (now Phase 4, 4.7) exists because of this. In exchange, a failing turn localizes the fault instead of just flagging the run.

**Revisit if.** Per-turn cost becomes prohibitive at scale; mitigation would be sampling turns rather than dropping the principle.
