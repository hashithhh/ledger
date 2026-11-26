# Amendment 6: unload, then wait for a cool GPU before each L8 run

Status: **APPROVED (owner, 2026-11-26)**. Edited and committed by the agent on
the owner's instruction of 2026-11-26. No guard is relaxed: the registered
40 C start limit (`docs/results/perf-gate-preregistration.md:318`;
`src/ledger/perf_contract.py:128`) is unchanged. This amendment adds a wait
only. **L8: NOT MEASURED** by this change; the agent ran no sampler, Ollama
call or GPU query, only tests with fakes.

History: the first version of this amendment (PR #46, `af8731f`, merged as
`c84cec4`) waited without unloading and started the run on timeout. The owner
replaced it on 2026-11-26 with the version below, after the diagnosis in
`docs/results/l8-session1-20261126-diagnosis.md`.

## 1. Evidence and root cause

L8 session 1, 2026-11-26,
`scratchpad/run9/l8-runs/L8-session1-20261126T071047995802Z` (owner run,
Linux, kernel 7.0.0-43, manifest v3b `4d719e8a…`, contract `633fc17b…`,
registration `192c251`):

| Run | Start temperature | Max | Decode rates (tok/s) | Reasons | Valid |
|---|---|---|---|---|---|
| 1 | 37 C | 65 C | 62.34, 62.29, 62.29 | `contract_unbound` (expected for L8) | yes |
| 2 | **42 C** | 67 C | 62.30, 62.26, 62.23 | `contract_unbound`, `gpu_start_temperature_high` | no |

Root cause: there was a cool-down before run 2, inside the run
(`src/ledger/perf_protocol.py` `_cool`, §4 step 1). It ran for 88 s with
run 1's model still loaded (3820 MiB) and returned on the first 40 C reading.
The **model unload** that step 1 does next woke the GPU (P8 to P3, 210 to
2130 MHz, 1.6 to 8.5 W), and it read **42 C** at `monitor_start`, which the
unchanged 40 C guard reads (`src/ledger/perf_gate.py:533`). The wrapper's
38 C wait (`scratchpad/l8-session.sh`) covered run 1 only, and run 1 started
with the model already absent. Full curve: the diagnosis, section 2.

## 2. Change

Before each L8 run, outside the run (`Session.cool`, called by `main_l8` with
`cool=True`):

1. Unload the model: `POST /api/generate {"model": <contract model>, "keep_alive": 0}`.
2. Read the GPU temperature every **5 s** with the wrapper's reader,
   `nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits`
   (first line).
3. Stop once every reading over **60 s** is at most **38 C**. A warmer or
   unreadable reading restarts the 60 s.
4. Give up after **45 min** (2,700 s). The run is then **not started** and is
   written as excluded with reason **`gpu_cool_timeout`**: no telemetry, no
   journal, no requests, `summary.valid` false, exit 2.

The record goes into the run document as `intercool`: target, hold, poll and
maximum, the unload result, `started_at`, `ended_at`, `waited_s`,
`timed_out`, and the series `[seconds since start, reading or null]`.

Code: `wait_gpu_cool` and the `INTERCOOL_*` bounds in
`src/ledger/perf_protocol.py`; `TEMPERATURE_QUERY` in
`src/ledger/perf_preflight.py`; `Session.cool`, `Session._excluded` and
`main_l8` in `src/ledger/perf_runners.py`. The fake GPU answers the same
query (`src/ledger/perf_fake.py`), so dry runs exercise the wait. Tests:
`tests/test_perf_intercool.py`; `tests/test_perf_runners.py`
(`test_l8_waits_for_a_cool_unloaded_gpu_before_each_run`,
`test_l8_never_cooling_excludes_each_run_before_any_decode`,
`test_the_in_run_cooldown_still_guards_runners_without_the_pre_run_wait`).

## 3. What does not change

- No registered guard or threshold: 40 C at the start, 70 C during the run.
- §4's run order (`prereg:410-414`). The in-run cool-down (600 s), the unload
  and verification, the VRAM settle, the idle check and the cold load all
  still run inside each run, in the same order. The run's own unload then
  finds the model absent, as run 1 of the session did (2 ms, 37 C).
- The 38 C, 60 s and 45 min values are runner bounds, like `COOL_WAIT_S`,
  2 C stricter than the guard. They are the values the wrapper already used
  before run 1; the wrapper polled every 10 s.
- The contract and the pins.
- The L9, L10 and calibrate runners and `rehearse` get no pre-run wait.
  PR #46 had added its wait to every real run; this version is L8 only.

## 4. Effect on hashes

| Item | Effect | Why |
|---|---|---|
| L8 manifest | v3b `4d719e8aed41…` is superseded, and so is the v3c built from `c84cec4` (`1e4380c0bbdc…`, PR #46 code). v3c rebuilt from the PR #47 merge commit `30e9b6f` and verified there: `c3afdfbf9ec65aee77857406947dc9d8ddea5ab233ea54db1ac572893ff4fbb3` | Runner files changed: `perf_runners.py`, `perf_protocol.py`, `perf_preflight.py`, `perf_fake.py` |
| L8 contract | unchanged, `633fc17bc427c33fb7c314635da0f908ce53dfeedc6fd4d4c72f0a373f8f9807` | No contract value and no `perf_contract.py` change; rebuilding from `pins-v3b.json` gave a byte-identical file |
| Pins | unchanged (`pins-v3b.json`) | Pins capture machine and model state, not runner files |

## 5. Session 1 of 2026-11-26

It is an **excluded attempt**: run 2 is invalid, so the session does not
supply its two runs, and run 1's valid result is not carried into a later
session (sessions are analysed whole). Its directory stays as recorded.
Before `aggregate`, excluded attempts must be moved out of the `--l8-dir` it
reads; otherwise it reports duplicate session/run outputs and does not pick
one. All six `L8-session1-*` attempt directories are in
`scratchpad/run9/l8-runs/` today.

## 6. How the wait is checked

There is no rehearsal of the wait (owner decision, 2026-11-26): `rehearse`
runs one run through `run_once` and does not reach `Session.cool`. The next
L8 session 1 is the test. A wait that never reaches its hold shows up as
`gpu_cool_timeout`, and that run takes no measurement.

## 7. Open points, UNVERIFIED

1. How long a 60 s hold at 38 C takes after a full run is not measured. Data
   so far: 72 s from 45 C to 40 C with the model loaded, and 37 C / 39 C
   300 s after an unload (`docs/results/perf-gate-amendment-5-linux.md:935`).
   In a warm room 38 C may not be reached in 45 min.
2. L9, L10 and calibrate run several runs back to back with no pre-run wait
   (section 3). Owner ruling, 2026-11-26: they get the same unload-first
   wait, as **Amendment 7 (PROPOSED)**, built only after all five L8 sessions
   are complete, so that every L8 session runs on one manifest (v3c,
   `c3afdfbf9ec65aee77857406947dc9d8ddea5ab233ea54db1ac572893ff4fbb3`,
   built from `30e9b6f`). No code for it until then.
3. For the owner to rule on separately: `prereg:318` bounds the temperature
   "immediately before unload/load sequence", while the code checks the first
   sample after the unload (`perf_gate.py:533`). This wait satisfies both
   readings.
