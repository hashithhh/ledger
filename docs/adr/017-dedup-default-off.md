# ADR-017: Candidate dedup defaults to "record signatures, fold nothing"

**Status: provisional, finalize after measurement** (unattended build, 2026-09-30). Owner to decide.

## Decision

- `LEDGER_DEDUP` defaults to **off**: every candidate gets its structural signature (vault 3.3), but no
  candidate is folded as a duplicate automatically. `LEDGER_DEDUP=structural` turns folding on.

## Why

- L4 (docs/results-ledger.md, 2026-09-30): the structural baseline measured **precision 49.3%, recall
  100%** on the seeded pair set; the vault's kill threshold (P < 70%) fired. All the false duplicates
  are task-completion failures with different root causes (prompt change, degraded retrieval,
  hallucination) that share one tool trace; folding them showed 4 queue entries for 6 real failures.
- A false duplicate hides a distinct failure from the reviewer; a missed duplicate costs one extra
  click. With precision this low, hiding is the worse error, so folding is opt-in.
- Caveats that cut both ways: synthetic workload, one-tool agent (little structural signal), and a
  deterministic reference judge. Real agents with richer tool traces may do better.

## Finalize after

- The embedding challenger (vault 3.3) once a local embedding model exists; or structural folding
  restricted to scorers where it measured precise (tool-call correctness, path efficiency) — both need
  the owner's call, and L4 re-run on real traces.
