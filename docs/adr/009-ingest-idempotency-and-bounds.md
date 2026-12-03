# ADR-009: Ingest idempotency and bounds

**Status: provisional, finalize after measurement** (written during the unattended build, 2026-09-30).
Owner-owned module (vault item 1.4 🧑): the owner rewrites `src/ledger/api/ingest.py` against
`tests/test_ingest.py`; this ADR records what the draft and its tests assume.

> **Amendment (2026-11-26, owner):** turn-list order is not part of a trace's identity (turn-order analysis, option B):
> `canonical_sha256` sorts turns by `turn_index`. For an old trace originally sent out of index order,
> the first replay must reproduce its original order to prove the stored fingerprint. That exact replay
> upgrades the fingerprint in the same transaction. Later replays can use any order.

## Decision

**Idempotency key** = (project, `trace_id`). The project comes from the API key, never the body.
**Fingerprint** = SHA-256 of the payload's canonical JSON (sorted keys, compact separators, UTF-8).

| Situation | Response |
|---|---|
| First POST of a trace | `201`, body `{trace_id, turn_ids, turn_count}` |
| Same payload again (any key order) | `201`, **byte-identical body**, header `Idempotent-Replay: true`, no new rows |
| Same `trace_id`, different payload | `409 {"error": "trace_conflict"}`; traces are immutable, nothing changes |
| Concurrent duplicates | exactly one inserts; the rest wait on the unique index, then replay or 409 |
| Invalid body / JSON | `422` |
| Missing, malformed, unknown or revoked key | `401` |
| Body over `LEDGER_MAX_BODY_BYTES` (default 5,000,000) | `413`, before the body is parsed |
| No `Content-Length` on POST | `411` (chunked uploads are not accepted) |
| More than 200 turns in one trace | `422` (`MAX_TURNS_PER_TRACE`) |

Saturation (`429` + reject counter) is ADR-010.

## Why

- A replay that returns the same status and bytes lets at-least-once clients retry blindly.
- `409` instead of silently overwriting: a trace whose content changes under the same id is a
  client bug, and overwriting would invalidate scores already computed for its turns.
- Rejecting on `Content-Length` bounds memory before parsing.

## Numbers to revisit

- 5 MB body cap and 200 turns per trace are guesses with no measurement behind them. Revisit
  after the load test (4.7) and after seeing real trace sizes.
- 201-on-replay (rather than 200) is a judgement call; flag for owner review.
