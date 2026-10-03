# identity.py — what it must guarantee

Run 6 Task 3 adoption aid (Claude, 2026-10-04). No code was changed to write it. Line numbers cite
**branch `draft/owner-fixes` at 7ef29a9 (run 7, final)** (the version you adopt); for identity.py, queue.py,
api/ingest.py, worker.py and scoring.py the branch and `main` are identical. Answers are in the matching
`*.ANSWERS.md`: read those only after you have tried the questions.

## Guarantees and why

`turn_id(project, trace_id, turn_index)` names a turn for the life of the system. Every other table that talks
about a turn (turns, jobs, scores, cases) keys on this string, so the function must be:

- **Deterministic and total over valid input.** The same triple always gives the same 64-character lowercase hex
  id; a retry, a replay, a crash-restart (L7) or a re-import all land on the same row. That is what makes
  at-least-once delivery safe.
- **Injective in practice.** Two different triples must not give the same id, including when characters could
  move across a field boundary. Plain concatenation fails this; the encoding must carry the field lengths.
- **Strictly typed.** Project and trace id are non-empty `str`; the index is a real non-negative `int`. A bool is
  an `int` in Python and must still be refused, or `True` silently becomes index 1.
- **Frozen.** The golden vector in `tests/test_identity.py` pins the output. Changing the function re-identifies
  every stored turn; it needs a versioned migration, never an edit.
- **Fed only canonical input.** The function does not normalise Unicode. That is safe only because callers can
  never pass two spellings of the same name: project names and trace ids are restricted to ASCII before they get
  here.

## Cold questions (contract sheet 1.4)

- C1. Why does the test with ("b1", 0) vs ("b", 10) exist, and which naive design fails it?
- C2. What breaks downstream if the golden vector changes, and what would a safe migration need?
- C3. Why reject `True` as a turn index when Python treats it as 1?
- C4. Should "café" in NFC and NFD be the same project? What does the current design say, and what would you choose?
- C5. Why hash the project name rather than the project's database id, and what does that cost?

## Harder questions (from the code and tests)

- H1. Where exactly is `turn_id` derived on the ingest path, how many times per request, and why must those
  derivations agree? Where do the `turn_ids` in the 201 response come from: the database or a computation?
- H2. A client resends a trace whose turns are identical but listed in a different order in the `turns` array.
  The turn ids are the same. Is it a replay or a 409, and which line decides?
- H3. The same `trace_id` is sent by two different projects. Name the two independent mechanisms that keep their
  turns apart.
- H4. Why is the hash seeded with the constant `ledger/turn_id/v1`, and what would a `v2` let you do that editing
  the function in place would not?
- H5. What does `turn_id("p\ud800", "t", 0)` do, which line raises, and why is that exception class acceptable
  to callers? Can such a project name reach this function in production?
