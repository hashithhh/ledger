# Run 8B Gate 4 — owner-run measurement runners (built and tested with fakes)

Branch `perf-gate-build` over the accepted Gate 3 commit `ae057c4`. Claude Code,
2026-10-17. Nothing is committed. **L8, L9 and L10 remain NOT MEASURED.** No
nvidia-smi, Ollama, model call, GPU preflight or measurement was run. Every
dry run uses the deterministic fake (`perf_fake`), and its outputs are
labelled `FAKE DRY RUN - CORRECTNESS ONLY - NOT EVIDENCE - NOT IMPORTABLE`.
The approved pre-registration and ADR-022 are unchanged (no diff since
`852e000`). Gates 1–3, including Gate 2's `NvidiaSampler`, are unchanged; no
tracked file is modified.

## Premises verified before writing

- `git log` showed `ae057c4` on `perf-gate-build`, and `git status` was clean
  apart from `Claude outputs/`.
- The spec files have no diff since `852e000`, either committed or in the
  working tree.
- The full Gate 2 API was read: `perf_collector.py` (542 lines) and
  `perf_telemetry.py` (365 lines). Gate 2's `NvidiaSampler.sample()` starts
  one `nvidia-smi --query-gpu=... --format=csv` process per poll. Gate 4
  therefore adds a separate loop reader and calls only `parse_gpu_csv`, as
  ruled.
- Ruling 3's values equal the contract's registered `GuardParameters`:
  `min_ram_gib=3.0`, `max_start_temperature_c=40.0`,
  `preload_memory_min/max_mib=400/900`, `request_timeout_s=120.0`.
- The workload prompts regenerate to the registered manifest SHA-256
  `0a40e135…dc77c`, and every runner checks this before any request.

## Owner questions, round 2

### 1. Promotion path (owner ruling)

- **L8 is measurement-only.** L8 run files carry `record` with
  `propose=false`. Imported, an L8 record is stored with exit 2
  (`contract_unbound`) and creates no case. With `propose=true` the Gate 3
  API refuses it (422), because the L8 contract has no B.
- **The first run under the frozen bound contract proposes.** Every full
  gate run under that contract (an L9 control run, or an L10 slot) now also
  carries `proposal_record`: the same record with `propose=true` and
  `baseline_provenance` taken from the L8 binding. A dry run carries
  `fake_proposal_not_importable` instead. L9 dose runs (dose contracts) and
  calibration attempts never carry one.
- **Import exactly one, in place of that run's plain record.** Import the
  first such run's `proposal_record` instead of its `record`: both have the
  same evidence hash, so the API refuses the second with 409. A later
  proposal for the same contract is also 409 (Gate 3 item 3).
- **The provenance points at the hash-listed L8 files.** Its
  `l8_manifest_sha256` is the hash of the binding's `l8_run_manifest`, which
  lists every L8 run file with its sha256. The API checks the provenance's
  structure, that B is the core's median of the 30 rates, and the
  `binding_reference` hash. It cannot read the L8 files; the runners
  re-verify those (`verify_baseline`).
- **Test:** `test_promotion_path_l8_measurement_only_then_first_bound_run_proposes`.
  It runs fake L8 → bind → fake L9 gross round 1. Through the real Gate 3
  API it then imports the L8 record (exit 2, no case), checks that an L8
  proposal gets 422, and proposes from the L9 control-before run (exit 0,
  case created, provenance stored). It then promotes, freezes a run,
  decides it with the control-after evidence (passed), and checks that a
  second proposal gets 409.
- **Fake marker.** The test strips the FAKE NUL artifact marker to exercise
  the real API path; a real run writes a `file://` journal artifact.
- **Result:** NOT RUN. Postgres was down when rechecked at 18:04 IST on
  2026-10-17, after it had been reported up (problem 1). The API cannot be
  shown to support this path until the test passes.

### 2. Real-hardware GPU smoke test

- **It did not exist before; it does now.** `setup.py` had no such command.
  Added: `setup.py gpu-smoke [--seconds 60]`. It runs the nvidia-smi loop
  reader alone: one `nvidia-smi --query-gpu=... --format=csv --loop-ms=250`
  process, no Ollama, no inference, nothing scored.
- **What it prints:** the sample count, the maximum receipt gap against the
  registered 2 s maximum, the tail gap, any stall or failure, and a verdict.
  The exit code is 0 only for `OK`. `STALL`, `SILENT`, `FAILED` and
  `BUFFERED_DELIVERY` are exit 2.
- **What it writes:** a FAKE-labelled file under `scratchpad/` (`"fake":
  true`, label `... NOT EVIDENCE`, no contract or evidence). It is not a
  Gate 3 record, so the API refuses it (422). It refuses to write outside
  `scratchpad/`.
- **Block buffering: the reader does not avoid a false stall.** If
  nvidia-smi block-buffers on a pipe, rows arrive in bursts. The reader
  then latches `gpu_stalled`, or the core reports gaps, and the run exits 2.
  That is a false stall, but it fails safe: never a silent gap, never a
  pass. The smoke test tells the two cases apart:
  - It compares receipt gaps with nvidia-smi's own row timestamps.
  - Rows produced on schedule but received late give `BUFFERED_DELIVERY`;
    a gap in nvidia-smi's own timestamps gives a true `STALL`.
  - Those wall timestamps are diagnostic only. They are never converted to
    perf_counter or used by a scored run (Gate 2 rule).
- **Tested with a real Windows pipe.** A python child that block-buffers its
  stdout (8 KiB) is diagnosed `BUFFERED_DELIVERY` (exit 2). The same child
  flushing each row gives `OK`.
- **If your hardware shows `BUFFERED_DELIVERY`, the runners cannot be used
  as built.** Making nvidia-smi line-buffer (for example a pseudo-console
  wrapper) or another capture design would need your decision. Whether
  nvidia-smi flushes per row on a pipe is UNVERIFIED until you run:
  `.venv\Scripts\python.exe scripts\perf\setup.py gpu-smoke --seconds 60`

### 3. The two bounded waits

| Wait | Maximum | On timeout | Recorded |
|---|---|---|---|
| Cooldown to ≤40 °C (§4 step 1) | `COOL_WAIT_S` = 600 s | exit 2: `cooldown_timeout`, plus the start-temperature preflight failure | `meta.waits.cooldown` |
| Model absence after unload | Shares `UNLOAD_WAIT_S` = 30 s from the unload request | exit 2: `unload_absence_timeout` + `model_not_unloaded` | `meta.waits.unload_absence` |
| VRAM drop into 400–900 MiB after absence | The remainder of that same 30 s | exit 2: `vram_settle_timeout` + `preload_vram_invalid` | `meta.waits.vram_settle` |

- Each record holds `started_at`, `ended_at`, `seconds`, `max_s` and
  `timed_out`.
- All three waits end before `marks.monitor_start`. That precedes the
  registered 10 s idle check, `load_started_at` and all scored requests, so
  the waits are outside the monitored and scored span.
- Tests: `test_waits_are_recorded_before_the_monitored_span` (run 2 of a
  session starts warm and waits more than 0 s) and
  `test_a_wait_timeout_is_exit_2_and_recorded` (each timeout is exit 2 with
  no evidence and no requests).

### 4. Judgement calls and mutation coverage

The 18 judgement calls are listed under "Judgement calls for the owner to
overrule" below. Calls 19–22 are new this round.

The mutation check (each branch disabled alone; its test must fail) covered
nine branches: loop death, stall and silence; ruling 1's slot outcome; an
INCOMPLETE slot blocking the dose row; the exact 3% boundary; the preflight
RAM floor; the manifest file-hash refusal; and provenance against the L8
files.

**Tested, but not mutation-checked:**
- Loop: an unreadable row, start failure, the clock-order latch, residency
  sampler death, stall and silence, and the host-line shape refusal.
- Smoke verdicts.
- Preflight: AC, scheme, start temperature, pre-load VRAM, model absence,
  checklist, and bounds read from the contract.
- The six pin refusals (prompt manifest, client config, model export,
  server version, digest, client version).
- The three wait timeouts.
- Mid-run request timeout, GPU stall, AC loss and memory excursion.
- Contract-hash mismatch, an edited B, a self-consistent forged
  provenance, and fake/real mode refusals.
- Candidate pinned-field changes.
- L8 and L10 bands, schedule rules, sensitivity eligibility,
  Clopper–Pearson, and control drift.
- API refusal of FAKE output.

**Not tested at all:**
- The real-mode watchdog thread (dry runs never spawn) and the real host
  and nvidia-smi processes (by rule).
- `verify_manifest`'s unknown or missing keys, and an `experiment` or `fake`
  mismatch on its own.
- `verify_baseline`: a missing or changed L8 file, an invalid L8 file, and
  fake/real L8 mixing.
- `verify_candidates`: guards changed beyond the memory clock, an unbound
  candidate, duplicate names, and a registration commit mismatch.
- A non-PASS binding file; L8 refusing a bound contract; the runners'
  refusal of output outside `scratchpad/` (`gpu-smoke`'s refusal is tested).
- Aggregate refusals of duplicate or mixed outputs.
- `dose_calibration`'s pair order; invalid calibration attempts; the
  sensitivity KILL verdicts.
- L10's missing-slot check.
- Unload POST failure, and `client_version_unreadable`.

### 5. Dry-run output and the Gate 3 API

- **Confirmed for output as written.** A dry-run run file posted to
  `/v1/perf/records` gets 422 (it is not a record). Its embedded
  `fake_record_not_importable` and `fake_proposal_not_importable` get 422
  too, because the NUL artifact URI is unstorable. Nothing is stored
  (`test_dry_run_outputs_are_never_accepted_as_real_evidence`: NOT RUN,
  Postgres down; see problem 1).
- **Not confirmed against deliberate editing.** If someone removes the NUL
  marker, the API stores the record and accepts a proposal under the FAKE
  contract; the promotion test above does exactly that, on purpose.
- **What still protects real runs:** the record stays bound to FAKE pins
  (Ollama version `FAKE-DRY-RUN`, a fake model digest), so it can never
  equal a real contract or decide a real contract's frozen run (that gives
  exit 2 `contract_mismatch`, tested).
- **What would close the gap:** one Gate 3 rule refusing contract snapshots
  whose `ollama_version` is `FAKE-DRY-RUN`. It was offered and deferred
  ("None now").

## Problems first

1. **The full non-slow suite has not been run. Postgres on
   127.0.0.1:55433 went down during this session.** A connect with a 5 s
   timeout fails, no `postgres` process exists, and nothing is listening on
   the port.
   - **Rechecked at 18:04 IST, after it was reported up.** TCP connects to
     127.0.0.1 on 5432, 55432, 55433 and 55434 all fail. There is no
     `postgres` process or Postgres service, and `LEDGER_TEST_DATABASE_URL`
     is not set.
   - **Nothing has restarted it.** `scratchpad/pg.log` was last written at
     13:19 IST (07:49 GMT). The only `postmaster.pid` under `scratchpad/` is
     stale (`session-20261008/pgdata`, 16 Oct 22:28), and no Postgres file
     there has been written since the crash.
   - **Memory is nearly exhausted.** Free RAM is 84–228 MiB of 15.3 GiB.
     Commit is 32.9 of 45.0 GiB, and the nonpaged pool is 1.9 GiB. Process
     working sets are small, so the memory is held outside ordinary
     processes. Postgres died under memory pressure before and would likely
     do so again.
   - **Not run:** the two database-backed tests
     (`test_dry_run_outputs_are_never_accepted_as_real_evidence` and
     `test_promotion_path_l8_measurement_only_then_first_bound_run_proposes`),
     `test_perf_api.py`, `test_perf_cli.py`, and the full suite.
   - **Passing:** all 377 database-free perf tests.
   - **Next:** the owner frees memory and starts Postgres, then the full
     suite runs once.
2. **Most host channels are UNVERIFIED on this laptop.** The host loop
   (PowerShell) reads AC from WMI `root\wmi BatteryStatus.PowerOnline`, the
   scheme-settings hash from `powercfg /qh SCHEME_CURRENT`, GPU engines and
   PIDs from `Get-Counter '\GPU Engine(*)\...'`, and CPU from
   `'\Processor(_Total)\...'`. None of these has an owner fixture. Every
   missing or unreadable value stays `None` or `counters_readable: false`, so
   the core reports exit 2. Nothing fills a value from the contract. The
   owner must run the script by hand and review its output before hashing.
3. **nvidia-smi loop output through a pipe is UNVERIFIED.** The owner's probe
   (`scratchpad/guard-probe-20261016-230001/clocks.csv`) proves the
   `-lms 250` format (one header, then one row per iteration), but it was
   redirected to a file. If nvidia-smi block-buffers when writing to a pipe,
   rows arrive in bursts. The reader then latches `gpu_stalled`, or the core
   reports gaps, so the run exits 2 rather than producing silent gaps. It
   may still make every real run invalid until resolved.
4. **The pins have no capture command.** `model_export_sha256` (sha256 of the
   canonical `/api/show` JSON), `power_settings_sha256` (sha256 of the
   LF-normalized UTF-8 `powercfg /qh SCHEME_CURRENT` text, as the host
   script computes it) and `client_config_sha256` (computed by `setup.py`)
   are Gate 4 definitions. The owner must produce the first two the same way
   for `pins.json`. A `setup.py capture-pins` subcommand would do this, but
   it is not built (ruling 8): see "Extras that need your answer".
5. **The default `--ollama-exe` path is a guess**
   (`C:\Users\hashi\AppData\Local\Programs\Ollama\ollama.exe`). `is_ollama`
   needs the exact server executable path, so pass the real one.
6. **The fake contract can still be imported if someone strips its
   markers.** A dry-run file posted as-is gets 422 (it is not a record). Its
   embedded fake record also gets 422, because the artifact URI contains a
   NUL character. If someone strips that marker, the record is still bound
   to FAKE pins (fake model digest, fake Ollama version): a real frozen run
   then exits 2 with `contract_mismatch` (tested). But the API would still
   *store* it as an orphan record, or accept a proposal under the FAKE
   contract. Closing that needs an API rule, which ruling 8 says to ask
   about.
7. **These tests were written alongside the code, not observed red first.**
   I disabled each of nine safety branches in turn, and each made its test
   fail: process death, stall, silence, ruling 1 (twice), the exact 3%
   boundary, the preflight RAM floor, the manifest hash refusal, and the
   provenance check against L8 files. Files were restored byte-identical.
   This shows the tests catch those defects, not that the defects existed.
8. **Two findings during dry runs led to protocol behaviour**
   (judgement calls 1–2):
   - The second run in a session started at 52 °C, so the runner now waits
     (bounded) for §4's "cool to the start bound".
   - The first sample after unload still showed 4,400 MiB, so the runner now
     waits (bounded) for a fresh GPU sample after model absence is verified.

## Files added (no tracked file changed)

| File | Purpose |
|---|---|
| `src/ledger/perf_loop.py` | `LoopReader` (one long-running process per channel; exit, stall, silence and unreadable data each latch exit 2), `GpuLineParser` (Gate 2 `parse_gpu_csv` per line), host JSON parser and PowerShell loop, `PeriodicSampler` (residency via Gate 2 `capture_residency`), `Telemetry` |
| `src/ledger/perf_preflight.py` | Shared preflight (ruling 3) with registered bounds read from the contract, the §4 owner checklist, hardware row parser, `client_config_sha256` |
| `src/ledger/perf_protocol.py` | One independent run in §4 order on Gate 2's `OllamaCollector`; `gate_result` takes the decision only from the core and can only add exit-2 reasons |
| `src/ledger/perf_experiments.py` | L8 aggregate and B binding, L9 calibration, detection, gross and sensitivity verdicts, L10 aggregate, schedule check, Clopper–Pearson |
| `src/ledger/perf_manifest.py` | Runner manifest (17 hashed files plus pins), B-from-L8 verification, L9 candidate verification |
| `src/ledger/perf_fake.py` | Deterministic fake Ollama, fake processes, virtual clock, FAKE contract |
| `src/ledger/perf_runners.py` | Runner mains and the dry-run scenarios |
| `scripts/perf/l8.py`, `l9_gross.py`, `l9_sensitivity.py`, `l10.py`, `setup.py` | Thin entry points; each puts this checkout's `src/` first on `sys.path` |
| `tests/test_perf_loop.py`, `test_perf_preflight.py`, `test_perf_experiments.py`, `test_perf_runners.py` | 89 tests |
| `docs/results/run8b-gate4.md` | This report |

## How the rulings are met (verified by test unless marked)

1. **Slot outcomes.** `slot_outcome`: exit 2 → `INCOMPLETE`, even when
   `decode_regressed` is true. A residency-only exit 1 is not "caught". Any
   `INCOMPLETE` slot (exit 2, or a round whose controls drift more than 3%
   from B) makes the L9 dose row `INCOMPLETE`, never PASS or KILL, matching
   L10. Tested in units and end to end: an exit-2 round 5 turns a 5/5 PASS
   row into `INCOMPLETE` with 4 caught.
2. **Runner separation.** There are four runner scripts plus `setup.py`.
   `l9_sensitivity.py` reads only `kind: "sensitivity"` candidates and
   reports `INCOMPLETE` (exit 2) while none is bound. The gross runner never
   reads sensitivity candidates (tested both ways).
3. **Preflight and checklist.** Each condition fails with exit 2 and
   `PREFLIGHT FAILED (exit 2) [code]: message`, naming the §4 guard.
   Equality passes (3.0 GiB, 40 °C, 400 and 900 MiB). Bounds come from the
   contract (a stricter contract tightens them). Every checklist item needs
   a typed `yes`, plus the performance mode and a reboot answer.
4. **Real transport and samplers.**
   - Requests use Gate 2's `OllamaCollector`: an httpx timeout of 120 s on
     connect, read, write and pool, plus its total-deadline check. A stalled
     connection is exit 2 `request_timeout` (dry-run `timeout` scenario).
   - GPU telemetry is one `nvidia-smi --query-gpu=... --format=csv
     --loop-ms=250` process per run. The host sampler is one PowerShell
     loop.
   - Death, stall (no sample for longer than `max_gpu_gap_s` = 2 s, or
     `max_host_gap_s` = 3 s for host and residency) and silence (no sample
     within 15 s of start) latch exit 2. Each is tested with a fake process,
     and death and stall also with a real child process and pipe.
   - A watchdog thread latches short stalls between explicit checks, and the
     core's gap accounting also applies.
5. **Hash binding.**
   - The manifest records sha256 for all 17 runner and library files
     (`RUNNER_FILES`), the contract SHA-256, model digest, Ollama version,
     registration commit, and (when present) the baseline-provenance and
     candidate-manifest hashes.
   - Any difference refuses before measuring, and no output directory is
     created. Each runner prints its own SHA-256, the manifest SHA-256, the
     contract SHA-256 and the registration commit.
   - No runner has a B argument (`--baseline` is an argparse error).
     L9 and L10 load the bound contract from `l8-binding.json` and verify it
     against the Gate 3 provenance rules. They then re-read the hash-listed
     L8 run files and require their rates and evidence hashes to match the
     provenance.
   - Both an edited B and a self-consistent forgery (rates, B and
     `binding_reference` rewritten together) are refused.
6. **Dry run.** Every runner reaches every exit code in dry runs:
   - L10 run: 0 / 1 (decode) / 1 (residency) / 2 (memory) / 2 (AC offline).
   - L9 gross detect: 0 / 1 / 2.
   - L9 sensitivity detect (with a FAKE bound candidate): 0 / 1 / 2.
   - L8 run: 0 / 2. L8 has no exit 1 because no B exists during L8 (judgement
     call 5).
   - Aggregates: L8 PASS → binding; L10 PASS on 20 clean fake slots; L9 gross
     PASS, and INCOMPLETE with an exit-2 slot.
   - The outputs are never importable (problem 6).
7. **No measurement.** Nothing touched nvidia-smi, Ollama or the GPU. Real
   mode refuses the FAKE contract, and dry-run mode refuses a real one.
8. **Scope.** No CLI commands, tables, migrations or API changes. Extras are
   listed below, for you to decide.
9. **No commit.** The commands are at the end.

## What each runner enforces, and where

Every runner, in `run_once` (`perf_protocol.py`), does the following before
any request. A failure at any step is exit 2.

1. Prompt manifest hash.
2. `client_config_sha256`.
3. Telemetry ready (`_wait_ready`).
4. Server version and model digest (`capture_identity`).
5. `/api/show` export hash.
6. `ollama --version` client version.
7. Hardware row.
8. Record-only conditions (boot time, Ollama process starts).
9. Cool to ≤40 °C (bounded wait).
10. Preflight before unload: checklist, RAM, AC, scheme, start temperature.
11. Unload with `keep_alive: 0`, then verify absence via `/api/ps` and
    `ollama ps`.
12. Preflight after unload: pre-load VRAM.
13. The 10 s idle window.
14. Cold load, then warm-up until the core's `assess_warmup` reports stable
    (or its limits are hit).
15. 3 × 12 scored requests.
16. Record-only 60 s idle, `first_after_idle_60s`, `wake` and `after_wake`.

The decision comes from `analyze_document` (the accepted core). Telemetry
failures latch in `perf_loop.py`. Each runner's own checks are in
`perf_runners.py`:

- **`Context`:** manifest, contract, baseline and candidates.
- **L8:** refuses a contract that already has B. A valid run means the core
  reports only `contract_unbound` and no Gate 4 reason.
- **L9:** the candidate manifest may change only `CANDIDATE_FIELDS` and the
  memory clock.
- **L10:** fixed B, 4 slots per session.
- **Aggregates:** refuse duplicate outputs and refuse mixed fake and real
  files.

## Commands and counts

PowerShell, `.venv` Python 3.13. Postgres went down before the final DB runs
and was still down on recheck (problem 1).

Round 2, rechecked 2026-10-17 18:04 IST (free RAM 228 MiB before the run):

| Step | Result |
|---|---|
| All database-free perf files (the ten below, minus the two DB tests in `test_perf_runners.py`) | **377 passed, 2 deselected** in 485 s |
| New Gate 4 tests collected | 89 |
| `ruff check` / `ruff format --check` on the 16 new Python files | All checks passed / 16 files already formatted |
| `test_dry_run_outputs_are_never_accepted_as_real_evidence`, `test_promotion_path_l8_measurement_only_then_first_bound_run_proposes` | **NOT RUN**: Postgres down |
| Full `pytest -m "not slow" -q` | **NOT RUN**: Postgres down |

Round 1:

| Step | Result |
|---|---|
| `test_perf_loop.py` | 11 passed |
| `test_perf_preflight.py`, `test_perf_experiments.py`, `test_perf_loop.py` | 44 passed |
| `test_perf_runners.py` (earlier run, before Postgres went down) | 24 passed, 1 error (Postgres `ConnectionTimeout` in the DB fixture) |
| All database-free perf files (`gate`, `contract`, `collector`, `telemetry`, `utilization_fixture`, `scorers`, `loop`, `preflight`, `experiments`, `runners` minus the DB test) | **359 passed, 1 deselected** |
| New Gate 4 tests collected | 70 |
| Mutation check (nine safety branches disabled one at a time) | 9/9 red, files restored byte-identical |
| `ruff check` / `ruff format --check` on the 16 new Python files | All checks passed / 16 files already formatted |
| `git diff --check` (tracked); CR and trailing-blank scan of untracked files | clean; 0 CR, 0 trailing blanks |
| Full `pytest -m "not slow" -q` | **NOT RUN**: Postgres down |
| `test_perf_api.py`, `test_perf_cli.py`, and the DB test in `test_perf_runners.py` | **NOT RUN** in this gate: Postgres down |

## Verified by test versus by reading, and UNVERIFIED

By test (fakes and invented inputs only): everything in "How the rulings are
met", plus the following.

- The dry-run run sequence produces core decisions identical in kind to
  Gate 3's (an unbound contract gives only `contract_unbound`; a bound one
  gives exit 0).
- B equals the core's `baseline_rate` over the 30 L8 file rates.
- The exact-decimal 3% boundary is enforced: 61.8 against 60.0 is the less
  severe band, though binary floating point computes 3.0000000000000027.
- The Clopper–Pearson 0/20 one-sided 95% upper bound is 13.9%, matching the
  §6 note.
- Schedule violations are caught, and duplicate outputs are refused.

By reading:

- The Ollama unload request (`{"model": m, "keep_alive": 0}` →
  `done_reason: "unload"`) and the `/api/show` request shape come from the
  Ollama docs on the **main branch**. Behaviour on v0.35.1 is UNVERIFIED.
- The loop-mode CSV framing comes from the owner's file capture.

UNVERIFIED (owner validation needed before hashing):

- Pipe flushing (problem 3).
- Every host channel (problem 2).
- The hardware query fields `power.default_limit` and `power.max_limit`, and
  their output format.
- The `ollama --version` text format.
- Whether `/api/show` is stable enough for `model_export_sha256`.
- Concurrent `/api/ps` and `ollama ps` captures during streaming generation.
- Whether warm-up converges within the registered 30 requests / 300 s on
  this machine (if not, exit 2 by design).
- Host-loop cadence. Each iteration takes about one `Get-Counter` sample
  interval plus `powercfg` and CIM calls, which must stay under the 3 s gap.
- Foreign CUDA detection (`cuda_guard_reference` stays an owner-supplied
  qualification).
- The prefill arm (`perf-prefill-v1`), which is not built (see extras).

## Judgement calls for the owner to overrule

1. **Cooling wait** (`COOL_WAIT_S` = 600 s, a runner bound) before the
   start-temperature preflight. This follows §4 step 1, "Cool to the start
   bound". If the GPU is still above 40 °C, preflight fails with exit 2.
2. **VRAM settle wait** (`UNLOAD_WAIT_S` = 30 s) after absence is verified.
   Preflight judges the first fresh sample; the registered 10 s idle check
   still covers every pre-load sample.
3. **Telemetry startup bound** (`STARTUP_S` = 15 s) for "silent". It is not
   a registered value.
4. **The checklist is confirmed once per session invocation**, not per run.
5. **Exit-code mapping.**
   - A run subcommand returns the worst decision exit code of its runs.
   - An L8 run is 0 (valid) or 2 (invalid); L8 has no exit 1.
   - An aggregate returns 0 for PASS, 1 for KILL, and 2 for AMBER,
     INCOMPLETE or NOT_ESTABLISHED.
6. **L8 validity** means the core's reasons are exactly
   `["contract_unbound"]`, with no Gate 4 infrastructure reason. §5 says
   absence of a not-yet-frozen residency is not an L8 error.
7. **Schedule reading.**
   - "≥4 h apart" is measured from the end of one session to the start of
     the next (the stricter reading).
   - "Three calendar days" means at least three distinct local start dates.
   - The reboot flag comes from the owner's answer, cross-checked against
     the recorded boot time for sessions 2–5.
8. **No silent selection.** Duplicate session, run, pair or round outputs
   make the aggregate INCOMPLETE or refused; nothing is picked
   automatically.
9. **Pin definitions** for `model_export_sha256`, `power_settings_sha256` and
   `client_config_sha256` (problem 4).
10. **Record-only diagnostics** all use the warm-up prompt.
11. **A failed scored request stops the run** (exit 2, no retry).
12. **Host identity** is the lowercased executable path. An unresolved PID
    becomes `unresolved-pid:N`, which is never allowlisted, so it causes
    exit 2. `is_ollama` requires an exact path match to `--ollama-exe`.
13. **L9 run order.** Each calibration attempt is a full reset, cool and
    warm sequence. Detection runs the control, then doses by
    `severity_order`, then the control. Calibration validity uses the
    core's `_guard_issues` and `_valid_request` on the 12 slot-1 records;
    the rate uses the core's `aggregate_attempt`.
14. **Gross verdict.**
    - The result is `NOT_ESTABLISHED` when the median d is below 15% or the
      injected residency is unverified; the outcomes are still reported.
    - Across doses the overall verdict takes the first that applies, in
      this order: KILL, INCOMPLETE, PASS, NOT_ESTABLISHED.
15. **Exact decimal comparison** for every 3% band (control drift, session
    spread, L10 offset), matching the core's B boundary. CV stays the core's
    float `sample_cv_pct`.
16. **Fake outputs.**
    - There is no `record` key.
    - The FAKE contract pins can never equal the registered contract.
    - The artifact URI contains NUL, so the API refuses it.
    - `source` is `correctness`.
    - The API is unchanged (problem 6).
17. **Real runs write only under `scratchpad/`.** Dry runs may write
    anywhere, for tests.
18. **L9 candidates** may change only `num_gpu`, `expected_residency`,
    `loaded_memory_interval`, `model`, `model_digest`, `model_export_sha256`
    and `client_config_sha256`, plus `guards.memory_clock_mhz`. This covers
    the 8B swap once it is bound. B and `binding_reference` must stay
    identical.
19. **(Round 2) A proposal form on every frozen-contract gate run.** Every
    full gate run under the frozen bound contract carries
    `proposal_record`, and the owner imports exactly the first one. The
    409 refusal enforces a single case.
20. **(Round 2) Smoke verdicts.** nvidia-smi's own row timestamps are used
    only to tell `BUFFERED_DELIVERY` from `STALL`, and never in a scored
    run.
21. **(Round 2) One budget for unload and VRAM drop.** Absence after unload
    and the VRAM drop share one 30 s budget, counted from the unload
    request.
22. **(Round 2) Fixed fake identity.** The fake server reports constant
    FAKE values for version, digest and client version instead of echoing
    the contract, so the pin-mismatch refusals can be tested.

## Extras that need your answer (ruling 8: not built)

1. **`setup.py capture-pins`.** This reads `/api/show` (metadata, no
   inference) and `powercfg` to produce `pins.json` with exactly the
   definitions the runners check. Without it, you compute those two hashes
   by hand.
2. **The prefill arm (`perf-prefill-v1`).** §3 calls for a report-only
   diagnostic subrun once per L8 session; it is not implemented.
3. **An API rule refusing FAKE-pinned contracts** (problem 6).
4. **Promoting the bound contract in Ledger: ruled in round 2.** L8 is
   measurement-only. The first bound-contract run (an L9 control or an L10
   slot) proposes, with provenance pointing at the hash-listed L8 files
   (owner question 1). Its database test has not run yet (problem 1).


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
