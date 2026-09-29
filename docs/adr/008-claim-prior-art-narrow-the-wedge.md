> Copied verbatim from the owner's vault (`Ledger - Decisions.md`) on 2026-09-30. The vault is the source of truth.

## ADR-008 — Claim prior art; narrow the wedge

**Decision.** The README concedes in its first paragraph that trace→dataset promotion exists (Langfuse, Braintrust, LangSmith, MLflow, Phoenix, Weave, Opik; automatic by rule in LangSmith, vendor-claimed in Confident AI). Ledger claims only: case-level dedup, human-gated promotion with audit trail, a merge gate, and **published judge reliability**.

**Context.** The original wedge sentence ("every eval tool scores against a hand-written set") was checked against primary docs on 2026-09-29 and is false.

**Verification record — read before trusting the "candidate" claims.** Subagent sweep, 11 tools, vendor/GitHub docs. Solid: Langfuse (datasets, experiment action with `RegressionError`), LangSmith (automation rules with "Add to Dataset"), Promptfoo (`fail-on-threshold`). **Single-fetch or vendor-claimed:** Confident AI auto-ingest (launch blog only), Braintrust "blocks merge" (own article; Marketplace page showed PR comment + `terminate_on_failure`). **Could not verify:** Weave CI/trajectory, Galileo datasets/CI, Inspect trajectory scorers, Opik CI, Phoenix dedup. **"No case-level dedup anywhere" and "no tool publishes judge reliability" are absence-of-evidence findings from a subset of each tool's docs — treat as unverified.**

**Consequences.** Smaller claim, defensible claim. A reviewer who knows the field sees a builder who checked.

**Revisit if.** A tool is found that already does case-level dedup — then the claim narrows to gated promotion + measured judge, and the project still stands as an engineering piece.
