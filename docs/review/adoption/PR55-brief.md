# PR #55 brief: turn order is not part of trace identity

For the owner's explanation of [PR #55](https://github.com/hashithhh/ledger/pull/55) (merged 2026-11-27) and the
follow-up legacy-replay fix in `bc782a0`. Line numbers are for `main` at 7b24a51. This is a map, not the answer.
Write the explanation yourself, from memory.

## What changed

- `src/ledger/schema.py:131` `canonical_sha256` now sorts `turns` by `turn_index` before hashing
  (`schema.py:141-143`). Before #55 the list was hashed in the order the client sent it.
- The order is total because `_turn_indexes_unique` (`schema.py:115`) rejects duplicate indexes.
- `tests/test_review_schema_fixes.py`: golden `g-2` (turns listed as 1 then 0) was re-pinned, and
  `test_reorder_turns_give_the_same_fingerprint` pins the new rule. `g-1` (one turn) did not move.
- Follow-up `bc782a0`: `canonical_sha256(legacy_turn_order=True)` keeps the old order, and
  `src/ledger/api/ingest.py:92` accepts a replay whose old-style fingerprint matches what is stored, and
  `ingest.py:94-98` rewrites the stored fingerprint to the new one (note the `AND payload_sha256 = %s` guard).
  [ADR-009 amendment](../../adr/009-ingest-idempotency-and-bounds.md) records this. Pinned by
  `tests/test_legacy_trace_replay.py`, which `owner_check.py` does not run.

## The decision behind it

ADR-009 amendment, owner decision 2026-11-26, option B of the
[turn-order analysis](../turn-order-analysis-run7.md). Option A kept order as part of identity.

## What you should be able to say cold

1. What the fingerprint is for (idempotency: replay vs 409 conflict) and what a false "different" costs a client.
2. Why sorting is safe only because indexes are unique.
3. Why one golden digest moved and the other did not.
4. What happens to a trace stored *before* #55 that was sent out of index order, on its first replay
   and on later replays, and why the old-order check exists at all.
5. What option A would have kept, and why you picked B.
6. One thing #55 does **not** change (for example: stored turn rows, turn ids from `identity.py`).

## Self-check

```bash
.venv/bin/python -m pytest -q tests/test_review_schema_fixes.py -k "fingerprint or golden"
.venv/bin/python scripts/owner_check.py schema
.venv/bin/python -m pytest -q tests/test_legacy_trace_replay.py   # needs LEDGER_TEST_DATABASE_URL
```
