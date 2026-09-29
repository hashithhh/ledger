> Copied verbatim from the owner's vault (`Ledger - Decisions.md`) on 2026-09-30. The vault is the source of truth.

## ADR-002 — Dedup by embedding similarity, not exact match

**Decision.** Candidate cases are de-duplicated against the existing suite using pgvector embedding similarity, not exact trace matching.

**Context.** Without dedup, a single systemic failure floods the suite with hundreds of near-identical cases.

**Rationale.** Two failures rarely repeat the exact same trace, but they often repeat the same *shape* of failure. Exact-match dedup lets near-duplicates flood the suite; embedding similarity catches "same failure, different wording."

> [!note] Amended 2026-09-29 — embeddings are now the *challenger*, not the default
> The baseline is a **structural signature** (tool-call sequence + failing scorer + normalised error), which needs no embedding model. Embedding similarity must beat it on the labelled pair set (L4) to earn the dependency. The "revisit if" clause below already anticipated this; it fired before the build started.

**Consequences.** ~~Adds pgvector as a hard dependency.~~ Adds pgvector only if the embedding challenger wins L4. Introduces a similarity threshold that itself needs tuning — and, per the portfolio's no-magic-constants discipline, an ADR of its own once the value is chosen.

**Revisit if.** Similarity threshold proves unstable across domains, or a cheaper structural-signature approach (tool-call sequence hashing) matches its recall.
