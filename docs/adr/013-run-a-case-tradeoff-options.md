# ADR-013b: Content storage off by default × "run a case" — options

**Status: Accepted: option B** (owner decision 2026-10-01; memo drafted in the overnight run of 2026-10-01).
Companion to [ADR-013](013-content-storage-is-opt-in.md) (content storage is opt-in; owner kept it off by default).

## The conflict, as the code stands

- With `projects.store_content = false` a turn keeps metadata only (ADR-013; table CHECK
  `metadata_only_has_no_content`). Ingest enqueues only the scorers that do not need content
  (`src/ledger/api/ingest.py:110`), so a metadata-only project only ever gets cases from the programmatic
  scorers (tool_call_correctness, path_efficiency).
- A case snapshot carries `input` only when the turn stored content (`src/ledger/cases.py:65-69`).
- Creating an eval run copies the input only from content-stored snapshots
  (`src/ledger/api/eval_runs.py:116-120`); a case without one is marked not runnable. Submitting an attempt
  for it returns **409 `case_not_runnable`** (`eval_runs.py:196-197`), and its verdict is **`error`**
  (`eval_runs.py:260-263`).
- Run state (ADR-019, `src/ledger/gate.py`): regressed if any case failed, else **error** if any case
  errored, else passed. So **a metadata-only project with even one promoted case can never get a
  `passed` gate run**: every run ends `error` (exit 2), or `regressed` if a real failure also occurs. The
  default install therefore has a review queue but no usable gate.
- L5/L5b were measured only on a project that opted in (`src/ledger/bench/l5.py:114`,
  `store_content = true`). Nothing has been measured for metadata-only projects.

## Option A: metadata-only cases cannot be promoted into the gate

Promotion of a case whose snapshot has `content_stored = false` is refused (409 with a clear message).
Reviewers can still discard it, or use it as a triage record.

- **Code:** `src/ledger/api/regressions.py` (`_decide`: check the snapshot before promoting);
  `src/ledger/cli.py` (message); the web decision form under `web/src/components/` (disable promote +
  explain); tests for regressions API, CLI and web. No migration. OWNER-REWRITE modules untouched.
- **Privacy:** unchanged. Nothing new is stored.
- **L5 can claim:** the gate catches reintroduced failures *for projects that opted into content storage*.
  **Cannot claim:** any gating for a default (metadata-only) install. The permanent exit-2 trap goes away.

## Option B: the reviewer supplies the replay input at promotion (per-case consent)

For a metadata-only case, `POST /v1/regressions/{id}/promote` additionally **requires** `input` (the
question to replay). It is stored on the case only, never on the turn, and the audit row records that a
human supplied it (a hash, not the text). Eval runs use the snapshot input or, failing that, this one.
Attempt turns in metadata-only projects keep storing no content (`_store_attempt` already obeys
`store_content`).

- **Code:** new migration 0009 (`cases.replay_input text NULL`, with a CHECK that it is only set on a
  promoted case whose snapshot has no content); `src/ledger/api/regressions.py` (PromoteBody + validation);
  `src/ledger/api/eval_runs.py` (create-run SQL: `COALESCE(snapshot->>'input', replay_input)`);
  `src/ledger/cli.py` (`promote --input`); web decision form + `web/src/types.ts`; tests (API, CLI, web,
  eval run on a metadata-only project). OWNER-REWRITE modules untouched.
- **Privacy:** the server stores only inputs a human deliberately typed for promoted cases, one per case,
  audit-logged. Outputs, context and tool arguments are still never stored for metadata-only projects.
- **L5 can claim:** the gate works on metadata-only projects for programmatic-scorer regressions whose input
  a reviewer supplied (needs a new L5 run on a metadata-only project to be a measurement).
  **Cannot claim:** that the replayed input equals the original. The server holds no input hash; adding
  one at ingest would change `api/ingest.py`/`schema.py` (OWNER-REWRITE). LLM scorers stay unavailable.

## Option C: inputs stay client-side (`ledger run --inputs FILE`)

The server never stores the input. The run is created with `client_inputs: true`; the CLI/Action reads a
user-kept file mapping `case_id -> input` and replays from it; the server accepts attempts for
content-less cases in such runs.

- **Code:** `src/ledger/api/eval_runs.py` (CreateRun flag, runnable logic, 409 made conditional, verdict);
  `src/ledger/cli.py` (`run --inputs`); `src/ledger/github.py` + `action.yml` (new input); tests. No
  migration. OWNER-REWRITE modules untouched.
- **Privacy:** best on the server (nothing stored), but the inputs now live in the user's repo or CI
  secrets, a different and less controlled leak surface.
- **L5 can claim:** same as B, but reproducibility depends entirely on the user's file; a missing or edited
  entry is undetectable server-side (no input hash, for the same OWNER-module reason).

## Recommendation: B (which includes A's guard)

1. It removes the "never passes" trap without weakening the default. Without an input, a metadata-only
   case simply cannot be promoted, which is Option A's behaviour.
2. It follows the existing pattern: ADR-005 already requires a human to write the expected behaviour at
   promotion; supplying the input is the same deliberate act, and it is audit-logged.
3. The suite stays server-side and frozen per run, so every CI runner replays the same cases (C gives
   that up).
4. It touches none of the five OWNER-REWRITE modules.

Cost: one migration, about six files plus tests, and a new L5 measurement on a metadata-only project
before the README may claim gating for default installs. If the owner prefers the smallest change now,
ship A first; B is a superset and can follow.
