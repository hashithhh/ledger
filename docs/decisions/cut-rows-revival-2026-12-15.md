# Can the failed and cut rows be recovered honestly? (2026-12-15)

Status: **PROPOSED.** Nothing here reverses the [2026-12-04 descope](descope-2026-12-04.md) until the
owner says so. No row below has been run since that decision, and no target, kill threshold or
registration is changed by this document.

## Rule applied

A pre-registered row that ran and failed is never rerun until it passes. It can only be followed by a
**new** row, registered before its data exists, with the old failure still reported next to it.
A row that was registered but **never run** (descoped or not measured) can still be run under its
original registration. Running it is not a second attempt, so it needs no new row, only an
append-only record of the conditions before the run.

## Row by row

| Row | What happened | Honest route back | What it costs | Who must act | Points (estimate) |
|---|---|---|---|---|---|
| L4 | Ran 2026-09-30, P 49.3%: kill fired. Already followed by two registered rows: L4b PASS (P = R = 100%, synthetic, designer leak) and L4c KILL (P 49.0%) | **None worth doing.** A fourth dedup row on synthetic faults keeps the same synthetic caveat. A row on real traces needs owner-labelled failure pairs, and the L2 Nexus traces carry no tool calls (known gap), so the structural signature has little to work with | Owner labels a pair set on real failures (hours), plus a new registration | Owner | 0 to 1. Keep L4 as a reported negative result; it is credible as is |
| L5b | Registered, never run (cost: about 138,000 Groq tokens per promoted case, PR #70). The 2026-09-30 0/20 run was deterministic by construction and does not count | **Run the original registration** after L2 ends. Tooling is merged (`ledger.bench.l5b`, `scripts/l5b-ci.sh`) | One promoted case = 60 Nexus calls. Groq now caps at 100 requests/day (L2 log, 2026-12-14), so one case fits one day once L2 is done; three cases take three days. Local judge (`docs/examples/l5b-ollama.env`), no Groq judge calls | Owner reviews and promotes at least one real L2 case (expected behaviour + reason, about 10 min each). The 20 runs are CI runs, so Ledger and Nexus must be reachable from GitHub runners, or the run is recorded as local with that deviation stated | about 5 |
| L6 | Registered, never run (needed live services and a reviewed suite in CI) | **Measure it from the L5b CI runs**, which run the gate on a reviewed suite. Must be fixed before any L5b run: L6 = median wall-clock of the valid L5b CI runs, all 20 reported, with the free-tier pacing (21 s between Nexus calls) stated as a condition | Nothing beyond L5b | Same as L5b | about 3 to 4 |
| L9 | Registered (v2, gross and sensitivity), never run | **Run the registration.** Sensitivity is already predicted INCOMPLETE (no bound candidate in 5 to 10%), so only gross detection can pass | Gross: 3 doses x 5 runs plus controls, with a cool-down of about 4 to 6 min before each run, about 3 to 4 h of GPU. Needs an owner-approved candidate manifest and an L9 wrapper (not built) | Owner: approve the manifest, run the wrapper (sudo power settings, Docker stopped, Claude desktop closed) | about 2 to 3 (gross only) |
| L10 | Registered (v2), never run. Wrapper and manifest v3e exist | **Run the registration.** 5 sessions x 4 slots, at least 4 h apart over at least 3 days, reboot mix | About 1 to 1.5 h per session, 5 sessions | Owner runs each session (same wrapper constraints as L9) | about 3 to 4 |

Point values are estimates on the vault's build 30 / proof 50 / ownership 20 method, which never fixed
a per-row split. They add up to roughly 13 to 17 of the 21 lost, not all 21, because L4 is not
recoverable on honest terms and L9 sensitivity is predicted INCOMPLETE.

## Order, if the owner reverses the descope

1. L2 finishes (in progress).
2. L3 labels and L1 final, which use the local GPU. L9 and L10 also need the GPU and a quiet machine,
   so they run after L1 final, not alongside it.
3. Owner promotes at least one real L2 case. Record C, the Nexus model and revision, and the L6 rule
   above in the results ledger before the first L5b run.
4. L5b and L6 together (one day per promoted case on the free tier).
5. L10 sessions and the L9 gross round, on days the owner can run the wrappers.

## What stays as it is

- L4's failure, L4c's kill and L4b's designer-leak caveat stay in the results ledger and README.
- The 2026-09-30 deterministic L5b fixture run stays labelled "deterministic by construction".
- No synthetic or fixture CI timing is relabelled as L6.
