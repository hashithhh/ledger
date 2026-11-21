# Run 8B Gate 3 — scorers, performance gate API, CLI and migration

Scope: items D, E, F and migration `0011`, on branch `perf-gate-build` over
accepted Gate 2 commit `d1572a8`. Codex drafted Gate 3 (see
`scratchpad/run8b-gate3-handoff.md`); Claude Code finished it on 2026-10-17
and then applied review items 1–4 and answered item 5 (section "Review round"
below). Nothing is committed. No registered number, prompt, hash, target or
kill changes; `perf_gate.py`, `perf_contract.py`, owner modules, the approved
pre-registration and ADR-022 are unchanged. All evidence used by these tests
is invented **CORRECTNESS ONLY** input. L8/L9/L10 remain **NOT MEASURED**.
No nvidia-smi, Ollama, model call, GPU preflight or measurement was run.

## Problems first

1. **Full non-slow suite after the review round: 1110 passed, 7 deselected, 1 warning in 367.07s (exit 0).** The owner
   confirmed the GPU idle before this run. Free RAM was 0.51 GiB at start.
   The first Gate 3 run (before the review round) was 1101 passed,
   7 deselected, 1 warning.
2. **New behaviour: some numbers are now refused at import (422).**
   PostgreSQL `jsonb` does not store every JSON number exactly. Probed on the
   test database: `-0.0` comes back as `0.0`, and `1e16` comes back as the
   integer `10000000000000000`. Once hashes are recomputed on read, such a
   record would fail its own hash check forever. Import therefore re-reads
   the stored rows inside the same transaction. If the stored form no longer
   hashes to what was sent, it returns 422 "not losslessly storable" and
   stores nothing. Before this round, such evidence was stored under a hash
   that the stored row no longer matched. Real evidence (seconds-scale float
   timestamps, integer nanoseconds) does not hit this. Float nanosecond
   timestamps at or above 1e16 would.
3. **B provenance puts a format on `binding_reference` for proposals.** A
   proposal's contract must carry
   `binding_reference = "baseline-provenance:sha256:" + sha256(baseline_provenance)`.
   This lives in the API only (`perf_contract.py` is unchanged), but it gives
   meaning to a free-text Gate 1 field (judgement call 10). An unbound contract
   with `propose=true` used to store an exit-2 record without a case. It is
   now refused with 422 and nothing is stored. With `propose=false` it is
   still stored as exit 2 `contract_unbound`.
4. **These tests were not observed red before their fixes.** I wrote the
   implementation before running the nine new review tests. To show that
   they detect the defects, I disabled each fix in turn and the matching test
   failed (6/6 mutations, files restored byte-identical; table below). That
   is evidence that the tests detect the defect, not a red-first run.
5. **B provenance is only partly verified (narrower than before).** The API
   now enforces structure, the core's own B formula (`perf_gate.baseline_rate`
   over the 30 rates must equal B exactly), the 5 sessions × 2 runs layout,
   distinct run evidence hashes, the registration commit and the binding into
   the contract hash. It does **not** check L8 validity, CV or session spread.
   It does not read the L8 artifacts behind `l8_manifest_sha256`, and it does
   not tie the run `evidence_sha256` values to stored records. Those remain
   the owner-run L8 runner's job plus human promotion.
6. **Carried from the first Gate 3 report (unchanged):** the quality-side
   isolation trigger on `traces`/`eval_runs` (judgement call 1). The
   ADR-022 lines 310–312 CLI naming discrepancy (the command names come from
   the prompt). Free RAM 0.54 GiB at the first suite run, and GPU state then
   UNVERIFIED.
7. **Still open, by design:** `propose=true` with exit-2 evidence stores the
   record and creates no case. ADR-022 lines 149–150: "A low rate without valid
   conditions is not a performance failure candidate." The response shows
   `decision.exit_code: 2` and `case_id: null`. There is no separate
   proposal-status field.

## Review round (items 1–5)

### Item 1 — hashes recomputed on every read

- New columns: `perf_records.analysis_sha256`, `perf_cases.snapshot_sha256`,
  `perf_runs.snapshot_sha256` (all `NOT NULL`, hex-checked), in migration 0011
  (still uncommitted, so edited in place).
- Every API read recomputes hashes (`_row` → `_verify_record` / `_verify_case`
  / `_verify_run`; `GET` record, case, case list, run and diff, and every
  internal read used to freeze or decide). A mismatch raises
  `StoredHashMismatch` → HTTP 500 naming the row and the failed fields. It is
  never served and never reclassified.
  - record: `evidence_sha256`, `payload_sha256`, `analysis_sha256`,
    `contract_sha256` (recomputed through `PerfContract.from_snapshot`, which
    re-derives the contract digest), plus `run_id` and `source` against the
    hashed payload.
  - case: `snapshot_sha256`; contract hash recomputed and equal across the
    column and the snapshot; `source_record_id`; `evidence_sha256` equal to
    the (verified) source record; B provenance re-checked.
  - run: `snapshot_sha256`; `case_snapshot_sha256` (new key in the frozen
    snapshot) equal to the verified case; contract hash equal to the case's;
    for decided runs, `result` equal to the bound record's verified decision,
    state/exit equal to it, and the two signal columns equal to the record's
    `reason_signals`.
- The chain run → case → source record and run → decided record is
  re-verified on each read. A tampered frozen run can no longer decide new
  evidence (500, nothing stored, run stays `running`).
- Import-time round-trip check (problem 2).

### Item 2 — B-provenance field

- `RecordBody.baseline_provenance` is required with `propose=true` and
  refused without it. Shape: `method` (`median_of_30_l8_attempt_rates`),
  `registration_commit`, `l8_manifest_sha256`, and ten `runs` of
  `{session, evidence_sha256, attempt_rates[3]}`. It is checked and hashed
  as sent (`perf_evidence.baseline_provenance_issues`). A failure returns 422
  listing every issue, and nothing is stored.
- The binding (problem 3) means the contract SHA-256 that Gate 4 runners will
  pin also commits to the provenance document.
- The case snapshot stores `baseline_provenance` and
  `baseline_provenance_sha256`. The frozen run snapshot inherits both. The
  `perf.propose`, `perf.promote` and `perf.discard` audit rows carry
  `baseline_provenance_sha256`, and promote/discard also carry the case
  `snapshot_sha256`.

### Item 3 — loud error on a duplicate proposal

- `propose=true` for a contract with a pending or promoted case returns
  **409**: "performance case #N is already pending|promoted for contract …;
  a new proposal needs that case discarded or a new contract". Nothing is
  stored. The check runs under the existing project `FOR UPDATE` lock, before
  evaluation. `ON CONFLICT DO NOTHING` is gone, so a case insert can no longer
  be silently skipped. An identical re-post is still an idempotent replay.

### Item 4 — stored distinction between residency_changed and vram_envelope_exceeded

- Record analysis gains `reason_signals`: separate `residency_changed`
  (`exit_code: 1`, basis Ollama split/size, in-scope mismatch timestamps) and
  `vram_envelope_exceeded` (`exit_code: 2`, basis whole-GPU suspicion
  interval, "SUSPECTED competing load", in-scope excursion timestamps)
  objects. `present` comes only from the core's `decision.signals`. It is
  `null` when the stream was not fully evaluated (unbound field,
  `invalid_evidence`, `residency_unreadable` or `gpu_telemetry_unreadable`),
  never `false`.
- `perf_runs` gains `residency_changed` and `vram_envelope_exceeded` boolean
  columns, written at decision time and covered by the run-immutability
  trigger. CHECKs: both NULL while running; both non-NULL for
  `passed`/`regressed`; both FALSE for `passed`. `diff` reports both per run.
  ADR-022 lines 306–308: "Persist `residency_changed` (Ollama-only exit 1)
  separately from `vram_envelope_exceeded` (memory-only suspicion/exit 2)".

### Item 5 — is the Run 8B prompt the authorization ADR-022 lines 315–316 require?

ADR-022 lines 315–316: "End-to-end case/promotion/audit/exit integration will
require separate tests and authorization."

- **Separate tests: yes.** `test_perf_api.py` and `test_perf_cli.py` cover
  import → review → promote → frozen run → decision → audit, every exit path,
  and now hash binding, provenance and duplicates. They use invented
  correctness-only evidence.
- **Authorization: an instruction exists, but no durable record does.** The
  only text authorizing the integration is `scratchpad/run8b-prompt.md`
  item E ("Gate extension: performance cases alongside quality cases, k-run
  policy consistent with ADR-018, exit-code contract unchanged, never a
  silent pass") and its Gate 3 line ("items D, E, F and the migration if
  needed"). `scratchpad/` is gitignored, so this is not in the repository. The
  approval record `852e000` approves the documents' text and marks ADR-022
  "Not implemented"; it does not authorize the integration.
- **Answer:** the prompt is enough authority to build and test the
  integration. It is not a durable authorization record, and I cannot supply
  one. Without editing ADR-022, the owner can record it in the Gate 3 commit
  message. The printed commit command includes such a line; delete it if
  that is not your decision.
- **Scope the authorization covers, as built:** the `/v1/perf` routes are
  installed in the API, but they change no quality decision, apart from
  refusing quality writes into a performance-enrolled project (judgement
  call 1). B cannot be promoted without provenance bound into the contract.
  Adoption remains gated by ADR-022's execution and adoption gates (L8 first,
  then L9, then L10), all **NOT MEASURED**.

### Tests that show each fix is detected (mutation check)

Each fix disabled alone; the named tests must fail; files restored and
re-hashed identical afterwards.

| Fix disabled | Tests run | Result |
|---|---|---|
| 1 hash recompute on read (`_row` skips `VERIFY`) | tamper ×4, tampered frozen run | 5 failed |
| 1b import round-trip refusal | lossless `-0.0`, `1e16` | 2 failed |
| 2 B provenance checks | provenance test | 1 failed |
| 3 duplicate refusal | duplicate test | 1 failed |
| 4 run signal columns written as NULL | exit-path test ×6 | 6 failed |
| 4b `present: null` when unevaluated | malformed timestamp test | 1 failed |

## What changed in the first Gate 3 session (unchanged by the review round)

Fixes to the three red tests left by the handoff (implementation changed,
tests unchanged):

- **(a) secondary adapters** (`scorers/performance.py`): `FirstChunkScorer`
  and `PromptEvalScorer` read the native Gate 2 `CollectedRequest.artifact()`
  fields: `started_at`, `first_chunk_at`, `ended_at`, `phase`, `error`,
  `terminal.done`, `terminal.prompt_eval_duration`. A request with an error,
  no terminal record or `done != true`, misordered timestamps, a nonfinite
  value, or a non-integer/nonpositive `prompt_eval_duration` is unavailable.
  Only `phase == "steady"` rows are summarized; cold/idle/warm-up stay in the
  raw evidence. First chunk is still described as a chunk, not a token.
- **(b) decode adapter**: each record passes the accepted core's own
  `perf_gate._valid_request` before a predicate is computed; otherwise
  `NotScorable`.
- **(c) `guard_results.checks`** (`perf_evidence.guard_checks`): named results
  from core codes only; no threshold is re-evaluated; a malformed channel
  leaves only its own checks `passed: null`; `valid` is true only if every
  named check passed. The decision still comes solely from `evaluate_run`.

Earlier review fixes: per-sample malformed timestamps in `comparisons()`;
CHECK NULL handling and record requirement; lock split in
`perf_project_isolation()` (quality writes take `FOR KEY SHARE`); case
immutability trigger with a `decision` array.

Files in the Gate 3 change set (no new files in the review round):

| File | Status |
|---|---|
| `src/ledger/perf_evidence.py` | new (review: provenance check, `reason_signals`) |
| `src/ledger/scorers/performance.py` | new |
| `src/ledger/api/performance.py` | new (review: read verification, provenance, duplicate 409, signal columns) |
| `src/ledger/perf_cli.py` | new |
| `migrations/versions/0011_performance_gate.py` | new (review: hash and signal columns, CHECKs) |
| `src/ledger/api/app.py`, `src/ledger/cli.py` | minimal wiring |
| `src/ledger/perf_telemetry.py`, `tests/test_perf_collector.py` | utilization column (Codex), reflow |
| `tests/fixtures/perf/owner-20261016/nvidia-smi-query-with-util.csv`, `README.md`, `sha256.json` | fixture prerequisite (Codex) |
| `tests/perf_support.py`, `tests/test_perf_scorers.py`, `tests/test_perf_api.py`, `tests/test_perf_cli.py`, `tests/test_perf_utilization_fixture.py` | tests (review: provenance helper, 9 new tests, 3 updated) |
| `docs/results/run8b-gate3.md` | this report |

## Commands and counts

PowerShell, `.venv` Python 3.13, native PostgreSQL 16.2 on `127.0.0.1:55433`
(`SELECT current_database(), current_user` returned `ledger_test`, `ledger`),
`$env:LEDGER_TEST_DATABASE_URL='postgresql://ledger@127.0.0.1:55433/ledger_test'`.

| Step | Result |
|---|---|
| First session, three Gate 3 files: handoff → fixes (a)-(c) → review tests on unfixed migration → migration fixes | 3 failed/34 passed → 37 passed → 2 failed/7 new passed → 46 passed |
| First session full `pytest -m "not slow" -q` | 1101 passed, 7 deselected, 1 warning in 260.41s |
| Review round: `test_perf_api.py test_perf_cli.py test_perf_scorers.py` | 55 passed, 1 warning |
| Review round: mutation check (table above) | 6/6 red, files restored |
| Review round: all eight perf test files | 331 passed, 1 warning (322 + 9 new) |
| `ruff check` / `ruff format --check` on the 14 Gate 3/wiring files | All checks passed / 14 files already formatted |
| Review round full `pytest -m "not slow" -q` (once, owner confirmed GPU idle) | **1110 passed, 7 deselected, 1 warning in 367.07s**, exit 0 (= 1101 + 9 new tests) |
| Fixture manifest `sha256.json`; `git diff --check`; CR/trailing-space scan of the six review-round files | 12 files, 0 mismatches; clean; clean |

The warning is the existing Starlette/httpx TestClient deprecation.

## Verified by test versus by reading

By test (invented inputs only): everything listed in the first report
(native API/CLI flow, all exit paths, late invalidity, individual guard
checks, malformed timestamps, adapters, SQL NULL constraints, lock behaviour,
atomic audit, concurrent imports, scorer drift, ambiguous contracts, diff
refusals, nonfinite/unbound evidence, migration round trip). Added in the
review round:

- Out-of-band edits are detected on read: record payload, record analysis,
  case snapshot and run snapshot.
- A tampered case cannot be frozen into a run.
- A tampered frozen run cannot decide evidence.
- `-0.0` and `1e16` are refused at import with nothing stored.
- Proposals need provenance. The wrong median, wrong binding, wrong session
  layout and unrequested provenance are each refused, and the provenance is
  carried into the case, the run and the audit.
- A duplicate pending or promoted proposal returns 409, and re-proposing
  after a discard works.
- Both signal streams are stored separately in the record and the run for
  decode, residency, memory, both, and late guard. The run-row CHECKs hold.
- `present` is `null` on unreadable GPU timestamps.

By reading: the jsonb number normalization was probed directly on the test
database (`-0.0 → 0.0`, `1e16 → 10000000000000000`, `1e-05` and `100.0`
unchanged). Other number shapes are UNVERIFIED beyond the round-trip check
that now guards them. READ COMMITTED and per-statement snapshots, as in the
first report.

## UNVERIFIED

- Physical provenance and freshness of imported evidence: the API stores
  artifact URIs plus syntax-checked SHA-256 strings; it does not fetch or
  attest them. Hash recompute on read proves the *stored rows* are unchanged
  since import, not that the artifacts exist or are fresh.
- B provenance beyond structure, formula and binding (problem 5).
- Read verification cost on large case lists: each listed case re-hashes its
  source record payload. Not measured.
- Foreign CUDA detection, cached-count semantics, utilization-guard
  sensitivity and silent partial offload: unchanged from Gates 1–2.

## Judgement calls for the owner to overrule

1. **Separate perf tables and separate projects** (ADR-022 lines 286–287,
   193); quality-side trigger on `traces`/`eval_runs` (`FOR KEY SHARE`).
2. **CLI beyond `record`/`diff`:** `pending`, `show`, `promote`, `discard`,
   `run` (ADR-022 lines 310–312 list CLI reporting as future design).
3. **`perf run --evidence`** imports external evidence; launches no inference
   (ADR-022 lines 186–187: replay re-invokes the real server). Real replay is
   left to the Gate 4 runners.
4. **Content-storing project required** for raw evidence.
5. **One active case per contract; several promoted contracts need an
   explicit `case_id`** (ADR-022 line 147).
6. **`guard_results.checks` names and grouping**; `valid` = every named check
   passed (ADR-022 lines 304–305).
7. **Secondary adapters still accept the draft's flattened fields** (ADR-022
   lines 117–121).
8. **Prompt-eval: non-integer or nonpositive duration is unavailable.**
9. **Duplicate proposal → 409** (was: silently no case). Recovery is discard,
   or a new contract.
10. **`binding_reference` format for proposals** and the provenance shape
    (problem 3). The alternative is to store provenance without binding it
    into the contract hash; then the Gate 4 contract pin would not cover it.
11. **Signal columns on `perf_runs` only.** Records keep the distinction in
    hash-bound `analysis.reason_signals`. NULL means "not evaluated"; a
    `regressed` run with `residency_changed = false` is a decode regression.
12. **Lossy-number refusal (422)** instead of normalizing evidence before
    hashing (problem 2), which keeps Ledger's evidence hash reproducible from
    the owner's raw file with `canonical_json`.
