# api/ingest.py — what it must guarantee

Run 6 Task 3 adoption aid (Claude, 2026-10-04). No code was changed to write it. Line numbers cite
**branch `draft/owner-fixes` at 2a61a17 (run-6 Task 2)** (the version you adopt); for identity.py, queue.py,
api/ingest.py, worker.py and scoring.py the branch and `main` are identical. Answers are in the matching
`*.ANSWERS.md`: read those only after you have tried the questions.

## Guarantees and why

`POST /v1/traces` is the only write path for agent data. ADR-009 and ADR-010 define its semantics:

- **Idempotent on (project, trace_id).** A client that timed out and retries gets the same answer whether or not
  its first attempt landed: same payload → the same 201 body, marked as a replay, nothing new written; different
  payload → 409, nothing changed. This is what makes at-least-once clients (ADR-014) safe.
- **Race-safe by the database, not by a prior read.** Concurrent identical posts create exactly one trace; the
  unique key decides, and the loser reads the committed winner.
- **All or nothing.** The trace row, its turns and their scoring jobs commit in one transaction (ADR-007: no dual
  write), so a turn can never exist without its jobs.
- **Bounded.** Oversized bodies (413) and malformed ones (422) write nothing; at saturation a NEW trace is refused
  with 429 + `Retry-After` and the refusal is counted, while replays and conflicts still get their normal answer.
- **Respects the content boundary.** A metadata-only project stores no content and never gets jobs for scorers
  that need content.
- **Authenticated per project.** A missing, malformed, unknown or revoked key is a 401; one project never sees
  another's traces.

## Cold questions (contract sheet 3.4)

- C1. Two identical POSTs arrive at the same millisecond. Which database mechanism guarantees one trace, and what
  does the loser see?
- C2. Why is a replay answered even when the system is saturated?
- C3. Why 201 (not 200) on a replay, and who decided that?
- C4. What exactly is written in one transaction, and what breaks if the jobs are enqueued in a second one?
- C5. A metadata-only project enables an LLM scorer. What should be enqueued, and what do the tests currently prove?

## Harder questions (from the code and tests)

- H1. **Idempotent insert race, the unhappy branch.** Two identical POSTs race; the winner's transaction then
  rolls back (say, enqueue fails). What does the loser's `INSERT … ON CONFLICT DO NOTHING` do, and what does its
  client receive?
- H2. **409 vs replay.** List three payload differences that produce a 409, and one difference a human would call
  "the same trace" that also produces a 409. Which line makes the decision?
- H3. **429 saturation.** Why does the reject counter survive the 429 even though the handler raises an exception
  inside `with pool.connection()`? What would break if the pool were not autocommit?
- H4. Saturation is checked outside the write transaction. What is the documented worst-case overshoot, what did run
  5 measure, and how can a single request overshoot with no concurrency at all?
- H5. A saturated system receives a *conflicting* payload for an existing trace. What status does the client get,
  and why is that the right answer?
