# schema.py — what it must guarantee

Run 6 Task 3 adoption aid (Claude, 2026-10-04). No code was changed to write it. Line numbers cite
**branch `draft/owner-fixes` at 2a61a17 (run-6 Task 2)** (the version you adopt); for identity.py, queue.py,
api/ingest.py, worker.py and scoring.py the branch and `main` are identical. Answers are in the matching
`*.ANSWERS.md`: read those only after you have tried the questions.

## Guarantees and why

`TracePayload` is the only shape a client can POST. It decides what is stored and what the idempotency fingerprint
is computed from, so it must:

- **Refuse what the server owns.** The project comes from the API key, never the body; unknown fields are refused
  everywhere, so a misspelled field is an error, not silently dropped data.
- **Refuse, at validation, everything the database cannot store.** Postgres `integer` columns, `text`/`jsonb`
  without U+0000, valid Unicode only, JSON without NaN/Infinity. A value that passes validation and then fails in
  the INSERT is a **500 inside the write transaction**, and clients retry 5xx: a deterministic client error becomes
  an infinite retry. These must be 422s (findings S1–S4, fixed on the branch).
- **Produce one fingerprint per distinct payload.** Two payloads the client would call "the same" must hash the
  same (key order), and two different payloads must not (NaN vs null, 1 vs 1.0). A false "same" silently drops
  data as a replay; a false "different" turns a retry into a 409.
- **Bound the request.** At most 200 turns, unique indexes, a bounded expected-step baseline, and a body-size limit
  (413) enforced before parsing (`api/app.py`).
- **Capture faithfully, judge nothing.** Free-form fields (arguments, results, metadata) are kept as sent; "no bare
  numbers" applies to scores, not traces.

## Cold questions (contract sheet 2.4)

- C1. Why must `project` never come from the body, and what attack does that close?
- C2. Two clients send the same trace with keys in different orders. Walk through why that is a replay, not a conflict.
- C3. Should `{"n": 1}` and `{"n": 1.0}` be the same trace? What does each answer cost?
- C4. Where should a NUL byte be caught, and why is a 500 the wrong answer?
- C5. Why 200 turns, and what in the system would you measure before raising it?

## Harder questions (from the code and tests)

- H1. **The lone surrogate.** A body contains `"\ud800"` (as a JSON escape) in a metadata value, and in another
  request as a metadata **key**. Before the branch fix, at which two points did this become a 500? Which lines stop
  it now, and why does the fix need a change outside `schema.py`?
- H2. **Why two walks?** `unstorable_value` runs in the `_storable` model validator and again inside
  `canonical_sha256`. Why is the second walk not redundant, and why does each walk use `model_dump()` rather than
  `model_dump(mode="json")`?
- H3. **1 vs 1.0.** Today `{"n": 1}` and `{"n": 1.0}` fingerprint differently. A JavaScript client and a Python
  client send "the same" trace that contains `1.0`. What happens on the second send, and why?
- H4. **NaN fingerprint merge.** Before the fix, what did `{"x": NaN}` in tool arguments fingerprint as, what was
  stored, and why was that worse than a 500?
- H5. `MAX_TURN_INDEX` is 2,147,483,647 while a trace holds at most 200 turns. Why is the index bound the column
  limit rather than 199, and why is `expected_min_steps` bounded at 1000 instead?
