# Run 8B Gate 4B verification and owner handoff

2026-10-19. No commit, staging, real smoke, measurement or inference was run.
**L8, L9 and L10 remain NOT MEASURED.** The pre-registration and ADR-022 are
unchanged. Only focused tests were requested; the owner runs the full suite.

## Checkout and environment

The supplied checkout reports branch `perf-gate-build`, HEAD `ae057c4` (Gate 3),
with Gate 4 files untracked plus `Claude outputs/`. This differs from the
owner's statement that Gate 4 was committed; reported during the turn.
No checkout/reset/staging action was taken. Several requested coverage tests
were already present at the start of this batch and are preserved.

Postgres `postgresql://ledger@127.0.0.1:55433/ledger_test` timed out with a
5-second connection timeout initially. After the owner's `start` message,
a recheck succeeded (`ledger_test`, port 55433); free RAM was 4.893 GiB
(4.066 GiB earlier). The two focused database tests were then started.
HTTP smoke rejection is tested at the real FastAPI route's request validation
boundary, with authentication overridden and no database connection.

Owner-supplied historical GPU smoke fact (not rerun by this agent):
`setup.py gpu-smoke --seconds 60` on 2026-10-19, idle GPU, no inference:
OK, 230 samples, maximum gap 0.2667 s against 2.0 s, tail gap 0.119 s, exit 0.
This establishes no pipe block-buffering there during that run. It does not
cover the PowerShell host sampler, real watchdog, real Ollama transport or
GPU under load.

## Completed implementation

- `setup.py host-smoke [--seconds 60]`, also `--ollama-exe` and `--out-root`,
  launches only the existing real Windows host sampler via `LoopReader`.
  No GPU process, residency polling, Ollama transport or inference is started.
  The executable path classifies process identities only.
- It reports sample count, maximum receipt gap against the registered 3 s
  host limit, tail gap, unreadable samples, failure and verdict. All non-OK
  outcomes return 2. Stalls remain invalid after recovery; missing host
  channel values fail rather than being filled. Fewer than two samples fail.
  Startup silence uses the existing 15 s startup allowance. No guard scoring
  or contract comparison occurs.
- JSON and raw-line journal live only under resolved `scratchpad/` paths,
  including when tests inject a child process. Output is FAKE-labelled,
  has no evidence/record payload and is rejected by the API with HTTP 422.
- `docs/runbooks/run8c-owner.md` supplies ordered PowerShell commands,
  checklist/RAM checks, input preparation, smokes, L8/L9/L10, proposal import,
  exit meanings, reporting, and stop/resume handling. Real candidate manifests
  require owner binding; the unimplemented registered prefill diagnostic is
  called out as a completeness blocker. No result is asserted.
- The optional Gate 3 rule fit a 13-line API change: request validation refuses
  a contract with either the fixed fake-server digest or `FAKE-DRY-RUN` Ollama
  version, before database access, for both owner and correctness sources.
  No Gate 1/2 files, core decision logic, migrations or spec were changed.
  Gate 4's promotion test now uses an explicit API-only synthetic identity,
  rehashing its contract and evidence together; it retains provenance,
  promotion, frozen-run and duplicate-proposal assertions. The dry-run test
  adds stripped-marker rejection and retains real-contract mismatch coverage
  using the separate synthetic fixture. Original runner outputs are untouched.
  This exact fake-identity refusal does not authenticate physical provenance
  or prevent deliberately rewritten invented identities.

## Focused validation

- Initial `pytest tests/test_perf_host_smoke.py -q`: **20 passed, 1 warning in 4.03 s**.
  Virtual time and one Python child only. Warning: existing FastAPI/Starlette
  TestClient httpx deprecation. Real PowerShell was not executed.
- After adding exact-boundary/recovered-gap cases, focused host-smoke plus
  fake-pin tests: **29 passed, 1 warning in 4.24 s** (22 host, 7 API).
- Initial requested gap-coverage selection: **14 passed, 55 deselected in
  165.54 s**. Covers missing/changed L8 files, missing/duplicate L10 slots,
  L8/L9/L10 duplicate/mixed outputs, real output confinement, unknown/missing
  manifest keys, unload HTTP/transport failure and unreadable client version.
  These tests were already present when this batch began; no duplicate tests
  were added. Each asserts the specific refusal/decision it covers.
- Three mutation spot-checks: **3/3 red**, each disabled alone and restored
  byte-identical by SHA-256 in `finally`: L10 missing-slot guard (otherwise
  PASS), unreadable client version (otherwise `client_version_changed`), and
  manifest key set (unknown and missing keys both otherwise allowed a run).
  The other requested gap checks passed but were not mutation-run here.
- One intermediate combined run was invalidated by this agent editing
  `perf_loop.py` after the test fixture wrote its hash manifest: **43 passed,
  1 failed, 2 errors, 67 deselected, 1 warning in 69.21 s**. The first error
  was `test_perf_runners.py:173`, L10 fixture expected exit 0 but received 2:
  `file hash differs: src/ledger/perf_loop.py`. L9 failed for the same reason.
  The hash guard worked; no check was weakened. A fresh frozen-source rerun
  was started; its session output was lost across interruption, so it is not
  counted. The final rerun writes its output to `scratchpad/gate4b-verification/`.
- The first new API fixture test indexed `analyze_document` as a dictionary;
  its documented tuple return caused a TypeError. The test call was corrected
  to unpack the decision, retaining the exit-0 assertion; subsequent 29-test
  focused run above passed.
- First focused database run: **1 passed, 1 failed, 1 warning in 67.33 s**.
  `test_promotion_path_l8_measurement_only_then_first_bound_run_proposes`
  failed at `test_perf_runners.py:486`: expected HTTP 422 for the L8 proposal,
  received 409. It imported the same evidence as a plain record first; the
  API's existing duplicate-evidence check precedes proposal validation.
  The test now checks the invalid proposal before importing the plain record,
  retaining the 422, measurement-only import and all later assertions.
  No production check or expected status was weakened. The dry-run refusal
  database test passed. Final rerun: **2 passed, 1 warning in 62.91 s**, covering
  measurement-only L8 import, unbound-proposal refusal, first bound proposal,
  promotion, frozen-run pass, second-proposal refusal, as-written fake refusal,
  marker-stripped fake refusal and cross-contract refusal.
- Final frozen-source selection: **48 passed, 67 deselected, 1 warning in
  166.07 s**. Includes all 14 requested gap cases, 22 host-smoke cases, 7 API
  fake-pin/synthetic fixture cases, and 5 existing GPU smoke cases. All hardware
  processes in tests were faked or replaced by Python children. Combined with
  the two final database tests, **50 focused tests passed**. The warning in each
  final invocation was the existing TestClient deprecation.
- Ruff check and format check on the six added/changed Python files: passed,
  all six formatted. `git diff --check`: clean. Initial formatting/line-length
  findings in additions were corrected. Ten runbook PowerShell code blocks
  parsed with zero errors; `setup.py host-smoke --help` matches its arguments.
- Final broader lint/format check: **all 19 Gate 4/API Python files passed**,
  19 already formatted. `git diff --check` and document whitespace scans were
  clean. The two protected spec files have no diff.

## Remaining work / limits

Requested implementation and focused verification are complete. The owner
still needs to run the full non-slow suite once. No full suite ran in this
batch. Real smoke commands and measurement commands in the runbook were not
executed. Request validation and the focused database path passed, but this
does not validate real Ollama transport or hardware provenance.

Unverified hardware remains: real host channels/cadence and host smoke,
watchdog thread, real Ollama transport and version text, `/api/show` stability,
concurrent residency captures, hardware query fields and GPU/host under load.
No previous untested-list item beyond the specifically exercised checks is
claimed covered by this batch.

## Files and staging paths

Added this batch:

- `tests/test_perf_host_smoke.py`
- `tests/test_perf_fake_pins.py`
- `docs/runbooks/run8c-owner.md`
- `docs/results/run8b-gate4b.md`

Changed this batch:

- `src/ledger/perf_loop.py`
- `src/ledger/perf_runners.py`
- `src/ledger/api/performance.py` (only the small optional Gate 3 rule)
- `tests/test_perf_runners.py` (synthetic API fixture, stronger refusal test,
  proposal-test ordering, formatting)

The other requested gap tests were already present and passed; their
production checks were restored byte-identical after the mutations.
`scripts/perf/setup.py` stays a thin entry point; the added subcommand is in
`perf_runners.py`. The old Gate 4 report remains a historical snapshot; this
report supersedes its database/fake-pin verification status.

This checkout still has the pre-existing Gate 4 files untracked. The complete
owner staging command below therefore includes those, not just this batch's
eight files. It was **not executed**. A read-only comparison of modified and
untracked paths confirms it leaves only `Claude outputs/` untracked, with no
Gate 4 file omitted:

```powershell
git add src/ledger/api/performance.py src/ledger/perf_loop.py src/ledger/perf_preflight.py src/ledger/perf_protocol.py src/ledger/perf_fake.py src/ledger/perf_experiments.py src/ledger/perf_manifest.py src/ledger/perf_runners.py scripts/perf/ tests/test_perf_loop.py tests/test_perf_preflight.py tests/test_perf_experiments.py tests/test_perf_runners.py tests/test_perf_host_smoke.py tests/test_perf_fake_pins.py docs/results/run8b-gate4.md docs/results/run8b-gate4b.md docs/runbooks/run8c-owner.md
```

Focused final commands (logs under `scratchpad/gate4b-verification/`):

```powershell
.venv\Scripts\python.exe -m pytest tests/test_perf_host_smoke.py tests/test_perf_fake_pins.py tests/test_perf_loop.py tests/test_perf_runners.py tests/test_perf_experiments.py -k "host_smoke or fixed_fake_pin or api_only_synthetic or smoke or verify_baseline_refuses_a_missing_or_changed or aggregate_refuses_duplicate_or_mixed or real_runs_refuse_output_outside or manifest_with_unknown_or_missing or failed_unload_request or unreadable_client_version or l10_a_missing_or_duplicate_slot" -q
$env:LEDGER_TEST_DATABASE_URL = 'postgresql://ledger@127.0.0.1:55433/ledger_test'
.venv\Scripts\python.exe -m pytest tests/test_perf_runners.py::test_promotion_path_l8_measurement_only_then_first_bound_run_proposes tests/test_perf_runners.py::test_dry_run_outputs_are_never_accepted_as_real_evidence -q --tb=short
```


## 2026-10-19 owner host-smoke status update (Prompt B)

The earlier not-run/unverified host-smoke status in this historical report is
superseded for the owner-supplied exploratory observations only. See the
[Run 8C Gate 4c hardware table](run8c-gate4c.md#owner-provided-hardware-context-fake-labelled-smoke--exploratory-only):
idle and loaded host-smoke observations include a hands-off loaded run with
33 samples in 60 s and maximum gap 1.696 s. These are FAKE-labelled smoke,
not L8/L9/L10 evidence, and were not executed by the agent. They do not verify
the activity-enabled sampler or concurrent full production path. The
sampler off/on/off ABA values and desktop-interaction observations are also
exploratory; the interaction effect's cause is not proven. The preceding
report remains a record of what was known and tested at its original date.
