# Adoption order for `draft/owner-fixes` (run 7, final branch commit 7ef29a9) — one page

**What "adopted" means for a module** (all four, in this order):
1. **You retyped it** (or re-derived each change line by line) on your own branch from `main`. No blind cherry-pick or
   merge of `draft/owner-fixes`; the branch is a reference, never merged.
2. **You can answer** that module's C1–C5 and H-questions in `docs/review/adoption/<module>.md` **without** opening
   `<module>.ANSWERS.md`; then you check against it.
3. **`owner_check` passes:** `.venv/Scripts/python.exe scripts/owner_check.py <module>` → 0 failed.
4. **The not-slow suite passes** on your branch: `.venv/Scripts/python.exe -m pytest -m "not slow"`.

Setup once (Git Bash, repo root): `export LEDGER_TEST_DATABASE_URL=postgresql://ledger:ledger-test@127.0.0.1:55432/ledger_test`
(Docker `ledger-test-pg`) or `…@127.0.0.1:55433/ledger_test` (the native scratch Postgres); then
`git switch -c owner/adopt main`.

| # | Module | Why this position | What the branch changes (read with `git show <commit> -- <files>`) | Commands |
|---|---|---|---|---|
| 1 | **schema** | Fixes 9 of main's 12 red tests (S1–S4); ingest builds on it | 17bac1b: `src/ledger/schema.py`, `src/ledger/api/app.py` (422 handler), `tests/test_review_schema_fixes.py`; 23117dc (5000-digit test). Decide turn order first: `docs/review/turn-order-analysis-run7.md` | `git diff main draft/owner-fixes -- src/ledger/schema.py src/ledger/api/app.py` → retype → `scripts/owner_check.py schema` |
| 2 | **ingest / auth** | Fixes the other 3 red tests (I1, a policy call); depends on schema | d063e12: `src/ledger/api/deps.py`, one moved case in `tests/test_review_ingest.py`. `api/ingest.py` itself is unchanged | `git diff main draft/owner-fixes -- src/ledger/api/deps.py tests/test_review_ingest.py` → retype → `scripts/owner_check.py ingest` |
| 3 | **identity** | No code change on the branch: adoption = understanding + owner_check | none (adversarial tests in 0851998 cover NFC/NFD) | `scripts/owner_check.py identity` |
| 4 | **queue** | No code change: F3 was solved without touching it (InvalidScore is a NotScorable) | none (0851998 adds max_attempts edge tests) | `scripts/owner_check.py queue` |
| 5 | **scorer_base** | Largest draft; depends on the judge-retry change in non-owner `llm.py` | 2a61a17 (F1–F3, InvalidScore, flipped test), 3a4822a (`llm.py` judge pre-checks), 7ef29a9 (rationale check, deep copy, one `is`→`==` in my draft test); main fixes 417b710 (`parse_reply`) and db86ef3 (argument cap) are already on main | `git diff main draft/owner-fixes -- src/ledger/scorers/base.py src/ledger/scorers/llm.py` → retype → `scripts/owner_check.py scorer_base` |

After all five: `.venv/Scripts/python.exe -m pytest` (slow included). Expected from the branch (run 7, native PG):
723 passed / 0 failed. Then the README's "CI on main is red" sentence (honesty patch) can go.

Policy calls to confirm while adopting (overrule any): S1 bounds (turn_index = int4 max, expected_min_steps ≤ 1000);
I1 stricter-than-RFC token whitespace; F3 bounds (1 MiB, depth 32, str keys); InvalidScore = NotScorable + ValueError;
TypeErrors still retried; judge rationale = parse failure vs judge metadata = JudgeError; argument cap 200 chars /
100 problems; turn order (A or B).
