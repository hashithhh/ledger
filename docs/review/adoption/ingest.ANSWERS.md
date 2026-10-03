# api/ingest.py — answers

Run 6 Task 3 adoption aid (Claude, 2026-10-04). No code was changed to write it. Line numbers cite
**branch `draft/owner-fixes` at 7ef29a9 (run 7, final)** (the version you adopt); for identity.py, queue.py,
api/ingest.py, worker.py and scoring.py the branch and `main` are identical. Answers are in the matching
`*.ANSWERS.md`: read those only after you have tried the questions.

**C1.** The trace row's primary key `(project_id, trace_id)` (`migrations/versions/0002_traces.py:48`) with
`INSERT … ON CONFLICT (project_id, trace_id) DO NOTHING RETURNING 1` (`src/ledger/api/ingest.py:85-89`). The loser's
insert waits on the unique index until the winner commits, then inserts nothing (`created is None`, `:90`), reads the
committed fingerprint (`:55-60`, `:91`) and returns the same body with `Idempotent-Replay: true` (`:99-100`).
Pinned by `tests/test_ingest.py:94` and `tests/test_review_ingest.py:52` (identical responses).

**C2.** A replay writes nothing, so it adds nothing to the backlog that saturation protects; refusing it would leave
a client that retried after a timeout unable to learn that its trace landed. The check only refuses when the trace
does not exist (`ingest.py:132-136`); ADR-010. Pinned by `tests/test_ingest.py:200`.

**C3.** ADR-009 table (`docs/adr/009-ingest-idempotency-and-bounds.md:14-15`) specifies 201 with a byte-identical body
for a replay, so a client can retry blindly and treat both identically (`:28`). It is flagged there as a judgement
call for the owner (`:37`). Implemented by the route's `status_code=201` (`ingest.py:115`) plus the header.

**C4.** Inside `with conn.transaction()` (`ingest.py:137-138`): the `traces` row (`:85-89`), all `turns` rows
(`:101-108`) and the jobs (`:110-111`). If jobs were enqueued in a second transaction, a crash between the two leaves
turns with no jobs: they are never scored, and a client retry is a **replay**, which returns at `:100` before any
enqueue, so nothing ever repairs it. That is the dual-write ADR-007 forbids.

**C5.** Only scorers that do not need content: `ingest.py:110` keeps a scorer if `ident.store_content` or
`NEEDS_CONTENT[name]` is false (`src/ledger/scorers/__init__.py:9-14`). The worker refuses again
(`src/ledger/scoring.py:87-88`, NotScorable). The frozen test `tests/test_ingest.py:214` proves only that no content
is stored; the job-level behaviour is pinned by the branch's `test_metadata_only_project_never_gets_llm_jobs` in
`tests/test_review_adversarial.py` (passes: LLM-only → 0 jobs; all four → the two programmatic scorers).

**H1.** The loser's insert was waiting on the winner's uncommitted index entry. When the winner rolls back, the
conflict disappears and the loser's INSERT **proceeds and inserts**: the loser becomes the creator and its client
gets a normal 201 (no replay header). The winner's client gets an error (500) and, retrying, gets a replay of the
loser's identical payload. No duplicate is possible; one trace exists. (Postgres semantics of `ON CONFLICT DO
NOTHING` under READ COMMITTED; not separately tested here: UNVERIFIED by a test.)

**H2.** 409 when the stored fingerprint differs (`ingest.py:91`): a different turn count
(`tests/test_review_ingest.py:169`), a changed output or argument, a changed `agent`/`metadata`, an `int` that became
a `float` (schema H3). "Same to a human" but 409: the same turns listed in a different order in `turns` (the
fingerprint keeps list order; `schema.py:141-147`; verified 2026-10-04), or a JS vs Python client spelling `1.0`.

**H3.** The pool opens connections with `autocommit=True` (`src/ledger/db.py:12,18`). The counter `INSERT … ON
CONFLICT DO UPDATE` (`ingest.py:64-67`) runs outside any explicit transaction, so it is committed immediately, before
the `HTTPException` is raised (`:68-72`). With a non-autocommit pool the statement would sit in an implicit
transaction, and returning the connection after an exception rolls it back: 429s would be served but not counted.
Pinned by `tests/test_ingest.py:185` and, under concurrency, `tests/test_review_ingest.py:67`.

**H4.** ADR-010 (`docs/adr/010-ingest-saturation-rule.md:25`): at most concurrent requests × turns per trace ×
scorers. Run 5 measured overshoot **0** at cap 4 with 16 concurrent 2-turn traces (n = 1 run, so the race did not
open; not proof it cannot) and **199** from a single 200-turn trace at cap 1. A single request overshoots because the
check counts the backlog **before** the write (`ingest.py:133`) and the write then adds turns × scorers jobs at once.

**H5.** 409. The saturation check lets every request through whose trace already exists (`ingest.py:134`), and a
conflict writes nothing, so it does not grow the backlog. The client learns the real problem (its payload differs)
instead of retrying a 429 forever.
