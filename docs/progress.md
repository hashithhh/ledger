# Ledger progress — 2026-10-08

This is the current repository snapshot. BUILD_STATE.md retains the historical session logs;
the results ledger retains all original measurement targets and failed results.

## Completed in this session

- [x] Recovered repository execution through the reviewed command runner.
- [x] Integrated the prepared schema, authentication, scorer validation and retry fixes, authorized by the owner.
- [x] Reproduced and fixed scorer-version drift in the regression gate (migration 0010, ADR-020).
- [x] Added the frozen L1b decomposed scorer as an opt-in (ADR-021); original mode remains available.
- [x] Preserved prompt and aggregation parity for all 72 valid check combinations.
- [x] Extended CI to exercise the actual Action: unchanged synthetic agent passes, injected loop fails.
- [x] Corrected stale claims; documented the current thin-service architecture.
- [x] Full Python suite: **768 passed, 0 failed**, including slow tests, 285.24 seconds.
- [x] React: **21 passed**, production build passes.
- [x] Ruff, formatting, lockfile, workflow/schema lint, Compose configuration and wheel build pass.
- [x] Frozen L1b inputs/script hashes unchanged; wheel contains the new scorer and prompt.
- [ ] Hosted CI verification: pending the verification-branch push.

Tests used an isolated native PostgreSQL 16.2 cluster on Windows (locale C, durability defaults,
shared_buffers 16 MB, loopback port 55433). These timings are not L6 and are not comparable with
the old low-memory/fsync-off sessions. A pre-change baseline reproduced 12 failures/550 passes
with 6 slow tests deselected; the prepared fix checkout separately passed all 743 tests.

## Still requires evidence or owner participation

| Item | What remains |
|---|---|
| Personal ownership | Owner rewrites/explanations are not satisfied by integrating AI-written fixes. |
| P0 question set | The owner-authored real-document question set was never supplied here. Historical probe results stay intact. |
| L1 final / ADR-006a | Shipping-scorer validity/default decision remains gated by real labelled turns. The opt-in implementation is not a new measurement. |
| L2 | At least 200 Nexus scripted turns over chosen real documents; no live Nexus source/credentials or corpus supplied this session. |
| L3 | At least 50 unseen real turns, labelled blind by the owner before scorer output. No labels created or opened this session. |
| L5/L5b realism | Existing measurements use deterministic agents/judges. Real stochastic-agent false-block evidence is still absent. |
| L6 | Gate wall-clock in an agent repository's CI remains unmeasured. This repo's synthetic Action test is a separate verification. |
| Nexus workflow | Needs a usable agent callable/endpoint and accessible Ledger service; Nexus application code stays unchanged. |
| Public release | Repository remains private; historical author-email review/rewrite remains an owner publication decision. |

Use [the L2/L3 runbook](runbooks/L2-L3-preflight-run6.md) for data preparation, and
[the owner adoption sheets](review/adoption/ADOPTION-ORDER.md) for the personal learning requirement.
Dedup folding stays off; metadata-only storage stays the default; no failed measurement is relabelled.
