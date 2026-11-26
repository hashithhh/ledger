# L8 session 1 of 2026-11-26: why run 2 started at 42 C, and the "y" stream

Status: DIAGNOSIS, no code change. Written 2026-11-26 from the raw files of
`scratchpad/run9/l8-runs/L8-session1-20261126T071047995802Z/` (git-ignored; not
modified). Times below are the runner's `perf_counter` seconds as recorded in
the run documents and journals; wall times are IST.

## 1. Summary

| Run | Started (IST) | Cool-down wait | First monitored GPU sample | Summary |
|---|---|---|---|---|
| run-1 | 12:40:48 | 0.00001 s (already 37 C after the wrapper's wait) | 37 C, P8 | valid, rates 62.34 / 62.29 / 62.29 tok/s, reasons `contract_unbound` only |
| run-2 | 12:47:45 | 88.05 s, ended at 40 C, not timed out | 42 C, P3 | invalid: `contract_unbound`, `gpu_start_temperature_high`; maximum 67 C |

The loop prompt's finding said there is no cool-down between runs. That is
not quite right: there is one, and it is the cause.

- `src/ledger/perf_protocol.py:194-204` (`_cool`) is §4 step 1 "Cool to the
  start bound": it polls the run's own GPU telemetry every `host_period_s`
  (1 s) and returns on the **first** sample at or under
  `max_start_temperature_c` (40 C, `src/ledger/perf_contract.py:128`), at most
  `COOL_WAIT_S` = 600 s (`perf_protocol.py:77`).
- Only after it returns does the run unload the model
  (`perf_protocol.py:396`, then `:406` `_unload_and_verify`), settle VRAM, and
  set `monitor_start` (`:421`). The start guard reads the first GPU sample
  inside the monitored window (`src/ledger/perf_gate.py:533`, window at
  `perf_protocol.py:495-496`).
- `src/ledger/perf_runners.py:465-469` runs `run-1` and `run-2` back to back.
  Run 1 ends with the model loaded (its post-idle and wake diagnostics), so
  run 2's cool-down runs **with the model still resident**, and the unload
  happens after the temperature has just touched 40 C.
- `scratchpad/l8-session.sh:72-84` waits for at most 38 C for 60 s, but only
  once, before the runner starts, so it covers run 1 only.

Mechanism: the cool-down exits with zero margin at 40 C, then the unload
wakes the GPU (P8 to P3, 210 to 2130 MHz, 1.6 to 8.5 W) and the temperature
rises 2 C within about one second, before `monitor_start`. The 40 C guard
itself is unchanged and correct to fire.

Note for the owner (no change proposed here): the pre-registration's bound is
"at most 40 C immediately before unload/load sequence"
(`docs/results/perf-gate-preregistration.md:318`), and step 1 orders cool,
then unload (`:412-414`). The code's guard reads the first sample after the
unload (`perf_gate.py:533`). Run 2 passed the bound as written in `:318`
(40 C before the unload) and failed the code's check (42 C after it). Which
reading is registered is the owner's question; the 40 C limit stays 40 C
either way.

## 2. Observed cool-down curve, run-1 end to run-2 monitor start

From the `gpu` `loop_line` records of `run-1.journal.jsonl` and
`run-2.journal.jsonl` (250 ms stream; one line kept per 5 s or per change of
temperature). `t` is seconds after run-1 `monitor_end` (1384.47). Memory
3820 MiB means the model is loaded; 12 MiB means it is absent.

| t (s) | Phase | P-state | SM MHz | Power W | Temp C | VRAM MiB |
|---:|---|---|---:|---:|---:|---:|
| -4.4 | run-1 last scored request | P0 | 2010 | 59.80 | 65 | 3820 |
| 0.4 | run-1 post-idle 60 s starts | P0 | 2595 | 52.95 | 59 | 3820 |
| 4.4 | | P3 | 2130 | 13.70 | 53 | 3820 |
| 12.4 | | P3 | 2130 | 13.39 | 50 | 3820 |
| 18.4 | | P8 | 300 | 2.40 | 48 | 3820 |
| 41.5 | | P8 | 210 | 1.70 | 45 | 3820 |
| 56.5 | end of post-idle | P8 | 210 | 1.67 | 44 | 3820 |
| 60.6 | run-1 wake diagnostics | P3 to P0 | 2130 | 8.33 to 60 | 51 | 3820 |
| 73.3 | | P0 | 2070 | 59.86 | 61 | 3820 |
| 78.0 | run-2 telemetry starts | P3 | 2595 | 25.88 | 52 | 3820 |
| 80.5 | run-2 cool-down starts (1464.07) | P3 | 2130 | 15.03 | 50 | 3820 |
| 95.3 | | P8 | 285 | 7.89 | 45 | 3820 |
| 99.3 to 121.5 | | P8 | 210 | 1.6 | 44 to 43 | 3820 |
| 126.4 to 141.5 | | P8 | 210 | 1.6 | 42 | 3820 |
| 144.5 to 164.5 | | P8 | 210 | 1.6 | 41 | 3820 |
| 167.5 | cool-down returns (1552.12), 40 C | P8 | 210 | 1.57 | 40 | 3820 |
| 167.6 | unload POST (1552.116, 2 ms, `done_reason: unload`) | | | | | |
| 168.1 | | P8 | 210 | 1.59 | 41 | 12 |
| 168.8 | VRAM settle | P3 | 2130 | 8.48 | 42 | 13 |
| 170.4 | run-2 `monitor_start` (1554.86) | | | | | |
| 170.6 | first monitored sample (1555.07), guard reads this | P3 | 2130 | 13.02 | 42 | 12 |
| 172.4 | | P5 | 300 | 5.13 | 41 | 12 |
| 176.4 | | P8 | 210 | 1.55 | 40 | 12 |

Observations:

- With the model loaded and the GPU at P8, cooling from 45 C to 40 C took
  about 72 s, and the last degree (41 C) about 23 s. The curve flattens close
  to the bound, so a wait that stops at the first 40 C reading has no margin.
- The model stayed loaded from run 1 into run 2 until the cool-down ended:
  VRAM read 3820 MiB from run-1 `monitor_end` to 1552.0, and run 2's first
  `/api/ps` (1462.46) lists `ledger-judge-qwen3-4b-8k`.
- After the unload the GPU passed through P3 and P5 and was back at P8 and
  40 C about 6 s after `monitor_start`, too late for the guard.
- Run 1 for comparison: the wrapper had waited for 38 C; the cool-down
  returned at once, the unload of an absent model took 2 ms, and the first
  monitored sample was 37 C at P8.

Implication for the fix (Amendment 6, `docs/results/perf-gate-amendment-6-intercool.md`): unload before waiting, and wait for a
margin held over time, not a single reading at the bound. One observation;
ambient temperature not recorded; the time a 38 C hold takes after a full run
is UNVERIFIED (Amendment 5 records 37 C and 39 C 300 s after an unload,
`docs/results/perf-gate-amendment-5-linux.md:935`).

## 3. The endless "y" stream after the session

What was seen: after the session ended (13:00:00 IST), a terminal printed "y"
repeatedly for about four minutes.

Checked, with file:line:

| Candidate | Finding | Endless "y"? |
|---|---|---|
| Runner checklist, `src/ledger/perf_preflight.py:250-265` | Exactly six `ask` calls (four items, mode, reboot), no loop. Reproduced with the six answers piped: 6 asks, confirmed, and the next `input()` raises `EOFError`. `Session` asks once per session (`src/ledger/perf_runners.py:319-320`). | No |
| `ask` default, `perf_runners.py:444` | `input`, which raises `EOFError` at end of input; nothing retries it. | No |
| Prefill, `perf_runners.py:470-479`; `src/ledger/perf_prefill.py` | No stdin reads, no `yes`. | No |
| Wrapper answers, `scratchpad/l8-session.sh:86` | `printf` writes six lines once and exits. | No |
| Wrapper prompts, `scratchpad/l8-session.sh:49-71` | Each `while :; do read ...` loop spins forever when its stdin is at end of input (`read` fails, the variable is empty). Reproduced: 21,268 lines in 0.2 s. It prints `please type yes (lowercase), or Ctrl+C to quit`, not `y`, and these loops run before the session, not after it. | No (a separate latent bug) |
| `grep` for a `yes` command in `scripts/`, `src/ledger/perf_*.py`, `scratchpad/*.sh` | None. | No |
| `/usr/bin/yes` with no argument | Prints `y` forever until interrupted. Reproduced. | **Yes** |

Most likely cause, UNVERIFIED: `yes` typed or pasted at a shell prompt (for
example a checklist answer entered after the runner had already exited, or
into another terminal), which runs `/usr/bin/yes`. This has happened on this
machine before: the owner's `~/.bash_history` has a bare `yes` command line
(line 1132, from an earlier run9 day, among pasted runbook lines). Today's
event cannot be confirmed from that file: it was last written at 12:22 IST,
before the session, and bash writes history when a shell exits. To confirm,
the owner can run `history | tail -20` in the terminal where it happened.

Not a runner bug on the evidence above, so the fix adds no runner change for
it. The wrapper's EOF spin is fixed in the local wrapper because it is a real
infinite loop, even though it is not this stream.

## 4. Evidence files

- `session.json`, `run-1.json`, `run-2.json`: `meta.waits`, `meta.marks`,
  `analysis.guard_results.issues`, `summary`, `evidence.gpu[0]`.
- `run-1.journal.jsonl`, `run-2.journal.jsonl`: `loop_line` (channel `gpu`),
  `metadata` (`/api/ps`), `unload`.
- Runner manifest `4d719e8a...` and contract `633fc17b...` as recorded in both
  run documents.
