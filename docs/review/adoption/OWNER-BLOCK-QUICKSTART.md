# Owner block quickstart (2026-12-14)

The post-release ownership block: five owner modules plus the [PR #55 explanation](PR55-brief.md). The bar is
yours: *if you can't explain it cold, it isn't done.* Nothing in this folder answers the questions for you.

## Where things stand on `main` (7b24a51)

- The owner fixes from `draft/owner-fixes` are already integrated into `main`, so the per-module sheets'
  line numbers (cited at `7ef29a9`) may be off by a few lines. Current entry points are listed below.
- `scripts/owner_check.py all` passes on `main`: identity 29, schema 106, ingest 45, queue 23 and scorer_base 149 tests,
  0 failed (run 2026-12-14 on PostgreSQL 16). The code side is green. What is left is your understanding.

## Order, entry points and time

| # | Module | Questions | Start reading at (`main`) | Your time |
|---|---|---:|---|---|
| 1 | [schema](schema.md) | 10 | `src/ledger/schema.py:47` `unstorable_value`, `:115` `_turn_indexes_unique`, `:131` `canonical_sha256` | ~1 h |
| 2 | [PR #55](PR55-brief.md) | 6 | same file, `:141`; `src/ledger/api/ingest.py:92` | ~30 min (right after schema) |
| 3 | [ingest / auth](ingest.md) | 10 | `src/ledger/api/ingest.py:75` `_insert_or_replay`, `:124` `post_trace`; `src/ledger/api/deps.py:10` | ~1 h |
| 4 | [identity](identity.md) | 10 | `src/ledger/identity.py:17` `_field`, `:22` `turn_id` | ~45 min |
| 5 | [queue](queue.md) | 10 | `src/ledger/queue.py:51` `claim`, `:68` `fail`, `:93` `reap` | ~45 min |
| 6 | [scorer_base](scorer_base.md) | 15 | `src/ledger/scorers/base.py:45` `InvalidScore`, `:63` `details_problem`, `:168` `Scorer` | ~1.5 h |

**Total: about 5.5 hours** to answer every question cold and check each against its `*.ANSWERS.md`.
If you also hold yourself to [ADOPTION-ORDER](ADOPTION-ORDER.md)'s original "retype it on your own branch" step
for schema, ingest and scorer_base, add about 2 hours.

## Per module loop

1. Read the module sheet's guarantees, then the code at the entry points above.
2. Answer the C and H questions out loud or on paper **without** opening `<module>.ANSWERS.md`.
3. Check against the answers. Redo any you missed the next day.
4. Run the module's tests and read what each one pins:

```bash
export LEDGER_TEST_DATABASE_URL=postgresql://ledger:ledger-test@127.0.0.1:55432/ledger_test
docker run -d --rm --name ledger-test-pg -e POSTGRES_USER=ledger -e POSTGRES_PASSWORD=ledger-test \
  -e POSTGRES_DB=ledger_test -p 127.0.0.1:55432:5432 postgres:16-alpine
.venv/bin/python scripts/owner_check.py <module>
```

Policy calls still listed in ADOPTION-ORDER for you to confirm or overrule while you go: S1 bounds, I1 token
whitespace, F3 bounds, InvalidScore as NotScorable, TypeErrors retried, rationale vs metadata errors, argument cap.
