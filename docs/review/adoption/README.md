# Adoption aid for the OWNER-REWRITE modules

Run 6 Task 3 adoption aid (Claude, 2026-10-04). No code was changed to write it. Line numbers cite
**branch `draft/owner-fixes` at 7ef29a9 (run 7, final)** (the version you adopt); for identity.py, queue.py,
api/ingest.py, worker.py and scoring.py the branch and `main` are identical. Answers are in the matching
`*.ANSWERS.md`: read those only after you have tried the questions.

| Module | Questions (read first) | Answers (read after) |
|---|---|---|
| `src/ledger/identity.py` | [identity.md](identity.md) | [identity.ANSWERS.md](identity.ANSWERS.md) |
| `src/ledger/schema.py` | [schema.md](schema.md) | [schema.ANSWERS.md](schema.ANSWERS.md) |
| `src/ledger/api/ingest.py` | [ingest.md](ingest.md) | [ingest.ANSWERS.md](ingest.ANSWERS.md) |
| `src/ledger/queue.py` | [queue.md](queue.md) | [queue.ANSWERS.md](queue.ANSWERS.md) |
| `src/ledger/scorers/base.py` | [scorer_base.md](scorer_base.md) | [scorer_base.ANSWERS.md](scorer_base.ANSWERS.md) |

Each question file has: what the module must guarantee and why; the five "explain it cold" questions from
`docs/review/owner-rewrite-contract-sheets.md` (C1–C5); five harder questions written from the code and tests
(H1–H5). Things noticed while writing are listed, without fixes, in
[findings-while-writing.md](findings-while-writing.md).

**Start with [ADOPTION-ORDER.md](ADOPTION-ORDER.md).** Suggested loop per module: try the ten questions cold → read ANSWERS → run
`.venv/Scripts/python.exe scripts/owner_check.py <module>` → retype or adopt.
