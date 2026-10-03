# identity.py — answers

Run 6 Task 3 adoption aid (Claude, 2026-10-04). No code was changed to write it. Line numbers cite
**branch `draft/owner-fixes` at 7ef29a9 (run 7, final)** (the version you adopt); for identity.py, queue.py,
api/ingest.py, worker.py and scoring.py the branch and `main` are identical. Answers are in the matching
`*.ANSWERS.md`: read those only after you have tried the questions.

**C1.** Naive concatenation gives `"b1" + "0"` = `"b" + "10"` = `"b10"`, so two different triples collide.
Each field is written as an 8-byte big-endian length followed by its bytes (`src/ledger/identity.py:17-19`,
applied at `:33-34`), so a character cannot move from one field to the next without changing a length. Pinned by
`tests/test_identity.py:43` (`test_no_ambiguity_between_fields`) and the boundary-shift review test
`tests/test_review_identity.py:49`.

**C2.** Every stored `turns.turn_id` (primary key, `migrations/versions/0002_traces.py:52`) and every jobs/scores/
cases row that references it would no longer match what ingest computes. A replay of an old trace would still hit
the existing trace row (same fingerprint → replay), but the response body is computed fresh
(`src/ledger/api/ingest.py:124-128`), so the client would receive turn ids that do not exist in the database.
L7's "0 lost / 0 double" and every idempotent replay depend on the id being stable. A safe migration needs a new
domain tag (`_DOMAIN`, `identity.py:14`), a migration that rewrites every turn id and every foreign key in one
transaction (or a mapping table), and a new golden vector, with the old one kept in a test for the old version.

**C3.** `bool` is a subclass of `int`, so `True` would hash as index 1 and collide with a real index 1 while
looking like a different value at the call site. The check is `identity.py:28` (`isinstance(turn_index, bool) or
not isinstance(turn_index, int)` → `TypeError`); pinned by `tests/test_identity.py:53` and
`tests/test_review_identity.py:64`.

**C4.** The function hashes UTF-8 bytes (`identity.py:33`) and does not normalise, so NFC and NFD "café" give
different ids (pinned as a decision in `tests/test_review_identity.py:71`). It cannot happen in production: project
names must match `^[a-z0-9][a-z0-9_-]{0,63}$` (`migrations/versions/0002_traces.py:24`) and trace ids
`^[A-Za-z0-9._:-]{1,200}$` (`src/ledger/schema.py:22`, DB CHECK `0002_traces.py:42`). Run 5's adversarial tests
confirmed both NFC and NFD are refused (`tests/test_review_adversarial.py`, the two `non_ascii` tests). Recommended
choice: keep ASCII-only names; then normalisation is moot.

**C5.** The name is what the client and every tool know (keys, CLI, adapters), it is stable across a database
restore or a rebuild where serial ids would differ, and anyone can recompute an id offline. Cost: a rename changes
every future id for that project while old rows keep the old ones, so a replay after a rename computes ids that do
not exist (see C2). There is no rename path in `src/ledger/admin.py`; keep it that way or version the ids.

**H1.** Twice per request: once for the response body (`src/ledger/api/ingest.py:126`) and once per row inside the
write transaction (`ingest.py:33`, called from `:107`). Jobs are enqueued with the body's ids (`ingest.py:111`), so
if the two derivations ever disagreed, jobs would point at turn ids that were never inserted. They agree because
both use `ident.project_name`, `payload.trace_id` and the same `t.turn_index`. The response ids are computed, not
read back from the database.

**H2.** A **409**. The fingerprint is the SHA-256 of the canonical JSON (`src/ledger/schema.py:131-148`), and
`sort_keys=True` sorts dict keys only; the `turns` list keeps the client's order. Ingest sorts turns by index
before inserting (`ingest.py:123`), but the fingerprint comes from the unsorted payload (`ingest.py:84`), and the
comparison at `ingest.py:91` then raises 409. Verified 2026-10-04: the two orderings give different fingerprints.
Whether that is right is a policy question (see findings-while-writing, item 1).

**H3.** (1) The project name is the first hashed field (`identity.py:33`), so the turn ids differ. (2) The trace
row's primary key is `(project_id, trace_id)` (`0002_traces.py:48`), and ingest's conflict check and fingerprint
lookup are scoped by `project_id` (`ingest.py:57-58, 87`). Pinned by `tests/test_ingest.py:161`
(`test_projects_are_isolated`).

**H4.** Domain separation: another use of SHA-256 over the same fields (for example a future trace id or case id)
cannot produce the same digest by construction, and the version is in the hashed bytes. A `v2` lets old and new
ids coexist during a migration (rows can say which version they were computed with); editing the function in place
silently re-identifies everything (C2).

**H5.** `project.encode("utf-8")` at `identity.py:33` raises `UnicodeEncodeError` ("surrogates not allowed").
That is a subclass of `ValueError`, the same class the function uses for empty names (`:27`), so callers that catch
`ValueError` handle it; pinned by `tests/test_review_identity.py:77`. It cannot reach the function from ingest: the
project name comes from the key (ASCII by the DB CHECK) and the trace id from the pattern-validated schema.
