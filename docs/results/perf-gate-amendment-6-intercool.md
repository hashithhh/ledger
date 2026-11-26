# Amendment 6 — wait for a cool GPU before every monitored run (PROPOSED, 2026-11-26)

**Status: PROPOSED.** Drafted by Claude; the owner approves or rejects. No guard is relaxed: the registered
40 C start limit (pre-registration §4 "Cold starting temperature"; `PerfContract.guards.max_start_temperature_c`)
is unchanged. This amendment adds a wait only.

## Evidence (before any change)

L8 session 1, 2026-11-26, `scratchpad/run9/l8-runs/L8-session1-20261126T071047995802Z` (owner run, Linux,
kernel 7.0.0-43, manifest v3b `4d719e8a…`, contract v3b `633fc17b…`, registration `192c251`):

| Run | Start temperature | Max | Decode rates (tok/s) | Reasons | Valid |
|---|---|---|---|---|---|
| 1 | 37 C | 65 C | 62.34, 62.29, 62.29 | `contract_unbound` (expected for L8) | yes |
| 2 | **42 C** | 67 C | 62.30, 62.26, 62.23 | `contract_unbound`, `gpu_start_temperature_high` | no |

Run 2's monitor started about 170 s after run 1's ended. Cause: `src/ledger/perf_runners.py` (`main_l8`) runs
`for n in (1, 2)` back to back; `scratchpad/l8-session.sh` waits for <= 38 C only before run 1. Amendment 5
anticipated this ("waits between runs are expected"; "Cool-down time between runs: TO BE MEASURED",
`perf-gate-amendment-5-linux.md` lines 935 and 1449), but no wait was built. Without it every session's
run 2 starts above 40 C and L8 (5 sessions × 2 valid runs) cannot complete.

## Change

`Session.run` (real runs only; fakes unchanged) now waits before each monitored run until the idle GPU reads
**<= 38 C for 60 s in a row** (5 s polls of `nvidia-smi --query-gpu=temperature.gpu`, nothing loaded; an
unreadable sample is not cool), up to 45 min. The run then starts. On timeout it still starts and the
unchanged 40 C guard decides (it excludes the run), so there is no new exclusion reason. The wait's series
and outcome are recorded in the run document as `intercool`. 38 C / 60 s is the target `l8-session.sh`
already used before run 1.

Applies to every real monitored run (L8, L9, L10, calibrate), all of which run back to back.

## Effects

- `src/ledger/perf_runners.py` is a RUNNER_FILE (`perf_manifest.py`), so the L8 manifest hash changes:
  rebuild as **v3c** and verify before any session. The contract and pins are not changed by this edit
  (no contract field added); confirm when rebuilding.
- The 2026-11-26 session 1 counts as an excluded attempt; its valid run 1 is not reused (sessions are
  analysed whole).
- Sessions get longer by the cool-down wait (measured per run in `intercool.waited_s`).

## Not explained

After the session a terminal printed `y` endlessly for about 4 minutes. It does not come from
`l8-session.sh` (answers are fed with `printf`). Source UNKNOWN; not part of this change.
