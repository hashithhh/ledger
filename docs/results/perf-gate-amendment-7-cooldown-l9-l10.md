# Amendment 7: the Amendment 6 cool-down before every L9, L10 and calibration run

Status: **APPROVED (owner, 2026-11-28, chat), text drafted 2026-11-27 by the agent.** Text only until built. Owner ruling of
2026-11-26 (`perf-gate-amendment-6-intercool.md` §7.2): L9, L10 and calibrate get the same unload-first wait,
**built only after all five L8 sessions are complete**, so that every L8 session runs on one manifest
(v3c, `c3afdfbf…`, built from `30e9b6f`). This draft changes no code, no runner file and no manifest. It was
written while L8 stood at 3 of 5 valid sessions; it uses no L8 rate and no cross-session number.
**L8, L9, L10: NOT MEASURED** by this document.

## 1. Problem

Every run checks the registered 40 C start limit on its first monitored GPU sample
(`src/ledger/perf_gate.py:533`; `docs/results/perf-gate-preregistration.md:318`). Amendment 6 made L8 wait
for a cool GPU before each run (`Session.cool`, called through `Session.run(..., cool=True)`,
`src/ledger/perf_runners.py:407-415`). The other experiments still run back to back with `cool=False`:

| Command | Runs back to back | Code |
|---|---|---|
| L10 `run` | 4 slots per session | `perf_runners.py:626-630` |
| L9 `detect` | control-before, one run per dose, control-after | `perf_runners.py:715-725` |
| L9 `calibrate` | the pair's attempts in fixed order (B, C) | `perf_runners.py:689-693` |

Without a wait, every run after the first starts with the previous run's heat. L8 session 1 of 2026-11-26
showed the effect: run 2 started at 42 C and was excluded with `gpu_start_temperature_high`
(`docs/results/l8-session1-20261126-diagnosis.md`). Since Amendment 6, the recorded inter-run waits before
run 2 were 272 s, 231 s and 337 s in the three valid sessions (`docs/results/l8-sessions.md`, `intercool`
column), so the GPU does need minutes to come back under the limit.

## 2. Change (to be built only after L8 session 5)

Pass `cool=True` to every `Session.run` call in L10 `run`, L9 `detect` and L9 `calibrate`. Nothing else in the
runs changes. The wait is exactly Amendment 6 §2, unchanged:

1. Unload the model (`POST /api/generate {"model": <contract model>, "keep_alive": 0}`).
2. Read the GPU temperature every 5 s with the same reader.
3. Stop once every reading over 60 s is at most 38 C; a warmer or unreadable reading restarts the 60 s.
4. Give up after 45 min. The run is then not started and is written as excluded with `gpu_cool_timeout`
   (no telemetry, no journal, no requests, `summary.valid` false, exit 2).

The `intercool` record is written into each run document exactly as in L8.

Tests to add with the code: for each of the three commands, a fake-GPU test that every run is preceded by
`intercool`, and that a timed-out wait excludes only that run while the command continues with the next.

## 3. What does not change

The 40 C start limit, the 5% decode allowance, contracts and their hashes, doses, workloads, prompts,
attempt counts, slot counts, session counts and spacing rules, the L9 pair order, and every pass, fail and
INCOMPLETE rule. The L8 sessions and their manifest (v3c) are untouched: the code lands after session 5.

## 4. Effect on hashes

The runner files change, so a new manifest (**v3d**) is built and captured before the first L9/L10 run, the
same way as v3c. The contract (`633fc17b…`) does not cover the runner files and is unchanged
(UNVERIFIED until the build: check with `capture-pins` / manifest verify, as for Amendment 6).

## 5. Cost

Each run after the first waits for a cool GPU. With the waits seen so far (231–337 s after a run), an L10
session of 4 slots adds roughly three such waits, and an L9 `detect` round with N doses adds N + 1. In a warm
room a wait can reach the 45 min limit: on 2026-11-27 the L8 wrapper's own 38 C pre-start wait timed out in the
evening (the session was not started; it ran later the same evening). Sessions should therefore be scheduled in
cooler hours. This is a scheduling cost, not a change to any rule.

## 6. Open points for the owner (decide before approval)

1. **Excluded runs in L10's count.** A slot excluded by `gpu_cool_timeout` is not a false block and not a pass.
   Proposed: report it as excluded, keep the registered 20 slots as the denominator only for valid slots, and
   require a replacement session if fewer than 20 slots are valid. The pre-registration does not say; the owner
   rules.
2. **L9 bracket symmetry.** In `detect`, the control-before and control-after runs bracket the doses. The wait
   applies identically before every run, so the bracket stays symmetric; a timeout of a control run makes the
   round INCOMPLETE under the existing rule (UNVERIFIED: confirm in `detection_round` when building).
3. **The wrapper.** L9/L10 need owner wrappers like `scratchpad/l8-session.sh` (pre-start 38 C check, power
   state, closed apps). Proposed: copy the L8 wrapper's checks, one script per experiment.

## 7. Owner decisions (2026-11-28, chat)

1. **Excluded L10 slots:** a slot excluded by `gpu_cool_timeout` is neither a pass nor a false block. L10 counts
   valid slots only; if fewer than 20 slots are valid, a replacement L10 session is run.
2. **L9 bracket:** accepted. The wait applies identically before every run, so control-before and control-after
   stay symmetric.
3. **Wrappers:** one owner wrapper each for L9 and L10, copying the L8 wrapper's checks (pre-start 38 C wait, power
   state, closed apps, Docker stopped).

Built together with Amendment 8 into `perf-gate-build` after the replacement L8 session, one manifest (v3d).

