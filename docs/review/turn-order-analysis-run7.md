# Is the order of the `turns` array part of a trace's identity? (run 7 Task 5, report only — no code changed)

**Status: analysis for the owner (Claude, 2026-10-04). Owner modules involved: `schema.py` (fingerprint) and
`api/ingest.py` (replay vs 409). Nothing was changed.**

## Reproduced (draft/owner-fixes 7ef29a9 code, TestClient, native PostgreSQL 16.2, throwaway DB)

| Request | Result |
|---|---|
| `order-1`, turns `[0, 1]` | 201 |
| `order-1`, turns `[0, 1]` again | 201, `Idempotent-Replay: true` |
| `order-1`, turns `[1, 0]` (same turns, same turn ids) | **409 `trace_conflict`** |
| `order-2`, turns `[1, 0]` first | 201 (out-of-order sends are accepted) |
| `order-2`, turns `[1, 0]` again | 201, replay |

Why: `canonical_sha256` dumps the payload with `sort_keys=True`, which sorts **dict keys only**; the `turns` list keeps
the client's order (`src/ledger/schema.py:131-148`). Ingest sorts turns by `turn_index` before inserting and before
building the response (`src/ledger/api/ingest.py:123-128`), so the stored rows and the 201 body are identical for both
orders; only the fingerprint differs, and `ingest.py:91` turns that into a 409.

## What the code, contract sheet and ADR say

- **Contract sheet** §2.1: "The canonical fingerprint is stable and ignores the **key order** of the input, but
  changes when content changes"; §3.1: "**Key order** in the body does not break idempotency". **List order is not
  mentioned.**
- **ADR-009** table: "Same payload again (**any key order**) → 201, byte-identical body, replay". Silent on list order.
- **Frozen test** `tests/test_trace_schema.py::test_canonical_hash_is_stable_and_order_insensitive_for_keys` pins
  dict-key order only. Nothing pins list order either way.
- **Golden fingerprints** (run-5 draft, `tests/test_review_schema_fixes.py:168-186`): one of the three pinned payloads
  lists its turns **out of index order** (`turn_index` 1, then 0). Under option B its digest changes.
- So neither A nor B is written down; the code implements A by accident of `json.dumps(sort_keys=True)`.

## The two options

| | **(A) Order is part of identity** (current behaviour; pin + document) | **(B) Order does not matter** (sort turns by `turn_index` before fingerprinting) |
|---|---|---|
| Idempotent replay | A replay must resend turns in the same order. Clients that serialise deterministically are fine. | Any order replays. |
| Clients sending out of order | Accepted. But a client that rebuilds the list from a set, a dict or parallel workers on retry gets a **409**: a hard failure for an at-least-once client, for a difference the server throws away. | Accepted, and retries in any order replay. |
| Fingerprint of existing stored traces (migration) | None. | Traces whose turns were **originally sent in index order**: unchanged (sorting is a no-op). Traces originally sent **out of order**: their stored `payload_sha256` no longer matches what a resend computes, so **a replay of such an old trace becomes a 409**. They cannot be re-fingerprinted: the raw payload is not stored (and content is absent for metadata-only projects). How many exist is unknown (order is not stored; UNVERIFIED). Practical scope today: test data and the synthetic runs; no production traffic exists. |
| Golden vectors / tests | Add one test pinning "reordered turns → 409" and a sentence in ADR-009. | One golden digest changes (the out-of-order one) and must be re-pinned; add a test "reordered turns → replay". |
| What it says about the data | The array order is information the client sent; but the server **does not keep it** (rows and responses are sorted), so A guards a value nobody can read back. | The trace is a set of turns keyed by `turn_index`, which is how it is stored, identified (`turn_id` uses the index) and served. |

## Decision: **B** (owner, 2026-11-26). Implemented in the owner's `schema.py` rewrite, before the first real data (L2)

Recommendation (Claude, run 7): **B**, done once, before the first real data

Reasons: the server already treats a trace as turns keyed by `turn_index` (storage, ids, responses); a 409 for a
difference it discards contradicts ADR-009's intent that a retrying client gets a replay; and the migration cost is
close to zero now (no production traffic; only replays of old out-of-order traces are affected). Implement it in
`schema.py` (owner module): sort `turns` by `turn_index` inside `canonical_sha256` only, re-pin the one golden digest,
add the reorder-replays test, and note in ADR-009 that fingerprints of traces first sent out of order before the change
no longer match. If the owner prefers zero change, choose **A** and pin it with a test; do not leave it implicit.

**The one-line statement for ADR-009 / README:**
- If B: "A trace is identified by its turns keyed by `turn_index`; the order of the `turns` array is not part of its
  identity, so resending the same turns in any order is a replay."
- If A: "The order of the `turns` array is part of a trace's identity: resend turns in the same order, or the request
  is a 409 conflict."
