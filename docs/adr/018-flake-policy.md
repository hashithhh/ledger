# ADR-018: Flake policy — 3 attempts per case, a majority must pass

**Status: provisional, finalize after measurement** (unattended build, 2026-09-30). Vault item 4.2:
"agents are non-deterministic; k runs per case, pass rule as an ADR. Without this the gate is noise."

## Decision

- Each promoted case is re-run **k = 3** times per gate run; a case **passes when a strict majority
  (2 of 3) of its attempts pass** (score >= the case's threshold). `k` and `min_passes` can be set per
  run (`ledger run --k 5 --min-passes 5` for a strict gate).
- A case is decided as soon as the rule allows (2 passes, or 2 failures), so the third attempt of a
  clear case can arrive late without changing anything.
- An agent crash on an attempt is a **failed attempt**. An attempt the scorer could not score (dead
  job) is an **error**: if errors are what decide the case, the case is `error`, never a pass.

## Why

- One flaky attempt out of three must not block a pull request (L5b, false-block rate, targets <= 5%);
  a real regression that shows up on most attempts must (L5, 5/5 kinds caught).
- 3 is the smallest k with a majority that tolerates one flake. Cost: 3x agent calls and 3x judge
  calls per case per run, which bears on L6 (CI wall-clock < 5 min).

## Finalize after

- L5b on a **non-deterministic** agent with a real judge (owner): the seeded agent and the reference
  judge are deterministic, so their L5b run cannot exercise this policy at all.
- L6 (owner, real CI): whether 3x fits the wall-clock budget for the suite size.
