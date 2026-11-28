# L8 result: decode stability, 5 sessions (2026-11-28)

**Verdict: PASS.** **B = 62.314840851717335 tok/s**: the core median of the 30 L8 attempt rates, computed by
`l8_binding` and not typed by hand.

The aggregate printed this verdict and B on the counted set below. Nothing in this document goes beyond
the registered rules (`docs/results/perf-gate-preregistration.md` §5, :572-598) as amended by
Amendments 6, 7 and 8.

## Counted sessions (start-time order)

| Label | Folder | Started (IST) | Declared rebooted | Boot (log) | Booted since previous (log) | Session median tok/s | Within-session CV % |
|---|---|---|---|---|---|---|---|
| 1 | `L8-session1-20261126T082823371675Z` | 2026-11-26 13:58:23 | yes | −6 | first counted session (declaration stands) | 62.3473497796129 | 0.0594 |
| 2 | `L8-session2-20261126T153321561999Z` | 2026-11-26 21:03:21 | no | −6 | no | 62.28232922123736 | 0.0751 |
| 3 | `L8-session3-20261127T133246486257Z` | 2026-11-27 19:02:46 | no | −4 | **yes** (disclosed below) | 62.29943581497612 | 0.0613 |
| 5 | `L8-session5-20261128T091027900140Z` | 2026-11-28 14:40:28 | yes | 0 | yes | 62.40004952082444 | 0.0681 |
| 4 | `L8-session4-20261128T134305170500Z` | 2026-11-28 19:13:05 | no | 0 | no | 62.21713383503291 | 0.0784 |

- The medians are listed in label order (1–5) in the aggregate report's `session_medians`, and the CVs in its
  `within_session_cv_pct`. Label 4 is the replacement for the excluded `L8-session4-20261127T184003088731Z`
  (owner decision, #58), so it ran after session 5.
- The boot indices are relative to the boot list captured on 2026-11-28 at 21:36:15 IST, which is why they
  differ from Amendment 8 §3, captured at 15:13 IST. The boots map one-to-one: the same boot ids, and the
  same previous-boot last entries (13:49:57, 18:02:58 and 14:20:16 IST).

## Gate checks

| Check | Rule | Value | Result |
|---|---|---|---|
| Worse CV (runs vs attempts) | ≤ 1% target, > 3% kills | 0.10774002458632834% (attempts 0.10584055407043265%) | pass |
| Session spread | ≤ 3% (over is AMBER) | 0.29360729097896426% | pass |
| Residency | identical in every run | `100% GPU;runner=llamacpp`, `3.9 GB`; memory 3820–3820 MiB | pass |
| Sessions | 5, labels 1–5 | 5 | pass |
| Calendar days | ≥ 3 | 3 (Nov 26, 27, 28) | pass |
| Spacing | ≥ 4 h between consecutive sessions | smallest gap: 5 → 4, 4 h 08 min | pass |
| Reboots (boot log, Amendment 8) | ≥ 2 after a reboot, ≥ 2 without | after: 1, 3, 5; without: 2, 4 | pass |

Report-only prefill coverage is INCOMPLETE in all five sessions (`gpu_start_temperature_high` in each
`prefill.json`, 5 measured requests). It is report-only and does not change the decode verdict
(`perf_runners.py`, "Report-only prefill"). Every hash is in the binding.

## Disclosures

1. **Session 3:** declared `rebooted=no`, but the boot log shows a boot since session 2. The boot log
   counts (Amendment 8, approved). The aggregate lists this under `schedule.disclosures`.
2. **First session 4 excluded** by owner decision (#58, verbatim in `docs/results/l8-sessions.md`). The
   decision was made before its rates were looked at. It is replaced by `L8-session4-20261128T134305170500Z`.
3. **Order of work:** both Amendment 7 and Amendment 8 say their code is built after the replacement
   session. The owner told me (2026-11-28, 18:27 IST) to proceed at once, so PR #60 was written while the
   replacement session was pending. The session itself ran from the laptop checkout at `6470c19` with
   manifest v3c `c3afdfbf…`, as its run documents record (runner `536b6620…`, contract `633fc17b…`). The
   new code was used only to aggregate.
4. **Merge state:** when this was written, PR #60 was green but not yet merged (merging is owner-only).
   The aggregate ran on its head `5a3be55` and was reproduced byte-identically (apart from the evidence
   file name) on GitHub's test merge `e23c484` (#60 into `perf-gate-build` `6470c19`). The runner
   files in `src/` and `scripts/` are identical in both trees. **After the merge, check that the merge
   commit's `src/` and `scripts/` trees equal `e23c484`'s.** If they don't, re-run the two commands
   below and replace this document.

## Merge check (2026-11-29)

PR #60 merged as `55f07a6`. `git ls-tree -r` of `src/` and `scripts/` in `55f07a6` is identical to the same
trees in `e23c484`, so the verdict above was computed on exactly the merged code. PR #62 (`777d891`, L10
counted set) changed `perf_runners.py` and `perf_experiments.py` after the verdict. The manifests rebuilt on
`777d891` are L8 v3e `5fbc50d64591136041a48d9e2c62e6c3070e694eeea02ffde59447242ef05b2c` and L10 v3e
`dfa3ef2e62b56f6ebd72eaa9bfabafb9535fc31f7c85d3f8e26bf239ffe71fd6` (from `l8-binding.json`). L10 runs on
L10 v3e. The L8 verdict stays tied to v3d.

## Code and identities

| Item | Value |
|---|---|
| Sessions ran on | perf-gate-build `6470c19`, manifest v3c `c3afdfbf9ec65aee77857406947dc9d8ddea5ab233ea54db1ac572893ff4fbb3` |
| Aggregate ran on | `5a3be55` (PR #60 head); reproduced on `e23c484` |
| Manifest v3d (L8, from `e23c484`) | `479c9ac42fe6a42aa9a1861780a7125ede1506b591e277cba561a099d6746f21` |
| Contract (unbound) | `633fc17bc427c33fb7c314635da0f908ce53dfeedc6fd4d4c72f0a373f8f9807` (unchanged by v3d) |
| Bound contract (with B) | `046407dca9a529f7f0f1ebb0195b4c4ab4851e8773399cbfe1acb17cd6328ed0` |
| Registration commit | `192c251` |
| Runner script | `536b6620a85a40fa070c9f0f45ef5ab42a84098ae1acc96fadd6db1677979e2a` |

## Evidence (`docs/results/evidence/l8-verdict-20261128/`)

| File | sha256 | What it is |
|---|---|---|
| `boot-evidence-20261128T2140.json` | `ad7420c8aa51fcbb270934bbdd1e6fa7a68e18e9bf14c1523df453bcdaea3e62` | `journalctl --list-boots -o json`, captured by the owner at 21:36:15 IST |
| `boot-evidence-20261128T2140.txt` | `f76395b04255ead931148f31b32c03c4d06ebe3bdd8e417c5e849012e9d666d5` | `date`, `uptime -s` (14:20:36, so no boot since session 5), `timedatectl` (RTC in local TZ: yes) |
| `l8-boot-evidence-20261128T2140.json` | `80880532470d68ef49fe3455c69d6577d95281f1e36098e4445dd6e146b0a25c` | `l8.py boot-evidence` output (last-entry rule) |
| `l8-binding.json` | `3b82a87f5a246c3621de7c5914cf2db3fba0639494104a331557eabaa33e809d` | the aggregate's binding: report, B provenance (30 attempt rates and evidence hashes), bound contract, run manifest |
| `l8-manifest-v3d.json` | `479c9ac42fe6a42aa9a1861780a7125ede1506b591e277cba561a099d6746f21` | L8 manifest v3d |

Raw folders: owner copies are in `~/ledger-evidence/l8/<folder>/`, with manifests in
`docs/results/evidence/l8/<folder>.sha256`. The two new ones (sessions 5 and replacement 4) were checked
against their copies with `sha256sum -c`. The three earlier manifests still match the raw folders.

## Reproduce

```bash
S="L8-session1-20261126T082823371675Z L8-session2-20261126T153321561999Z L8-session3-20261127T133246486257Z L8-session5-20261128T091027900140Z L8-session4-20261128T134305170500Z"
python scripts/perf/l8.py boot-evidence --journal boot-evidence-20261128T2140.json --l8-dir scratchpad/run9/l8-runs \
  --sessions $S --out l8-boot-evidence-20261128T2140.json --contract l8-contract-v3b.json --manifest l8-manifest-v3d.json
python scripts/perf/l8.py aggregate --l8-dir scratchpad/run9/l8-runs --sessions $S \
  --boot-evidence l8-boot-evidence-20261128T2140.json --contract l8-contract-v3b.json --manifest l8-manifest-v3d.json --out l8-binding.json
```

## What this unlocks

The L9 and L10 manifests are built from this binding (`setup.py manifest --experiment L9-gross|L10
--binding l8-binding.json`) on the merged v3d code. Every L9, L10 and calibration run now waits for the
GPU to cool before it starts (Amendment 7).
