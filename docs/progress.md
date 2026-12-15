# Ledger progress — updated 2026-12-15

BUILD_STATE.md retains the historical session logs; the results ledger retains all original
measurement targets and failed results. Earlier dated entries document the scope at the time.

## Progress model (2026-12-15, owner)

The owner kept the 2026-12-04 scope and declined to revive the cut rows. Progress counts only what is
in scope: build 30, in-scope proof 29, ownership 20, out of 79. The 21 proof points of the rows below
are out of the denominator. They are not counted as earned, and nothing in this repo claims they were
measured.

| In scope | Status (2026-12-15) |
|---|---|
| Build | Done |
| L7, L8, L1/L1b noise, release | Recorded in the results ledger; repository public since 2026-12-14 |
| L2 | In progress (187 of 200 answered turns, run resumed 2026-12-15) |
| L3 + L1 final | Waiting on the owner's 50 blind labels |
| Ownership | Done 2026-12-15 by explanation, not rewrite: the owner answered 15 written questions and 3 live follow-ups on the five owner modules (`identity.py`, `schema.py`, `api/ingest.py`, `queue.py`, `scorers/base.py`) and PR #55, all graded correct by Claude against main 736a6b2. The live format makes outside help harder but cannot rule it out; the record is kept in the owner's notes, not in this repo |

| Out of scope | Why it is not counted |
|---|---|
| L4 (dedup) | **Reported failure.** L4 and L4c fired the P < 70% kill threshold; L4b passed only on synthetic data with a designer leak. No dedup claim; folding stays off (ADR-017). |
| L5b (stochastic agent, real judge) | Descoped 2026-12-04: not measured. The 2026-09-30 0/20 run was deterministic by construction. |
| L6 (Nexus gate CI wall-clock) | Descoped 2026-12-04: not measured. Repository CI timings are not L6. |
| L9, L10 (performance gate detection and false blocks) | Descoped 2026-12-04: not measured. L8 PASS stands on its own. |

Estimated score (the per-row split is an estimate, never pre-registered): **64 / 79 ≈ 81%** now
(build 30, proof 14, ownership 20); about 69 / 79 after L2, and 79 / 79 after L3 and L1 final.

## Definition of done (2026-12-04)

- **L2** — Record the count of answered and ingested turns from the frozen Nexus workload against
  the 200-turn target.
- **L3** — Record scorer agreement against 50 blind owner labels on real turns.
- **L1 final** — Record the final judge-noise measurement.
- **Release** — Publish the release.

The owner descoped L6, L9, and L10 on 2026-12-04 to limit calendar time and owner effort. The owner
also descoped stochastic L5b because the full campaign costs an estimated 138,000 Groq tokens per
promoted case. [Scope decision](decisions/descope-2026-12-04.md)

**Post-release ownership block.** The personal rewrites and explanations are guided by the
[owner adoption sheets](review/adoption/ADOPTION-ORDER.md).

## Status on 2026-12-03

P0.2 is frozen. The owner committed the 220-question set in `ee6b16d` and PR #63 merged it into
main. L2 still needs a recorded count of answered turns. L3 still needs the owner's blind labels.

## Status on 2026-11-26

- `main` includes the performance-gate work and the deployment layer (PR #50, merge `6f045b6`).
- Owner decisions of 2026-11-26 (PR #45): ADR-006a accepted, provisional until L3 (Compose and Helm
  default to the decomposed task-completion scorer); ADR-017 accepted (folding off, no dedup claim);
  Nexus tool-call gap option A (tool_call_correctness and path_efficiency are not measured on Nexus).
- Deployment layer (vault 4.12-4.18), from
  [`deploy-layer-2026-11-22.md`](results/deploy-layer-2026-11-22.md) and
  [`overnight-2026-11-26.md`](results/deploy/overnight-2026-11-26.md): 4.12 chart in CI; 4.13 chart on
  the laptop; 4.14 GitOps sync recorded
  ([`d4-gitops-20261126T061835Z.txt`](results/deploy/d4-gitops-20261126T061835Z.txt)); 4.16 OTel
  collector PASS; 4.17 worker scrape PASS; 4.18 Terraform in CI and the laptop RAM gate; 4.15
  autoscaling not run. Crash safety on Kubernetes (O4): no valid verdict; the SIGKILL redesign (O4b)
  ended INCOMPLETE (19 of 40 kills confirmed; 0 lost, 0 double-scored;
  [report](results/deploy/k8s-sigkill-20261126T151846Z.txt)).
- Performance gate (ADR-022): pre-registered
  ([`perf-gate-preregistration.md`](results/perf-gate-preregistration.md)); amendment 6 approved 2026-11-26,
  amendments 7 and 8 approved 2026-11-28. **L8: PASS** (worse CV 0.108%, session spread 0.294%,
  B = 62.314840851717335 tok/s; [`l8-result.md`](results/l8-result.md), sessions in
  [`l8-sessions.md`](results/l8-sessions.md)). L9 and L10 not measured.
- L2: the workload runner can pace and resume, and `scripts/l2_question_set.py` validates and freezes a
  question set (PR #49). The owner subsequently froze the real-document question set on 2026-11-28 (220 questions
  over the 22-paper corpus, PR #63).

## Completed in the session of 2026-10-09

- [x] Recovered repository execution through the reviewed command runner.
- [x] Integrated the prepared schema, authentication, scorer validation and retry fixes, authorized by the owner.
- [x] Reproduced and fixed scorer-version drift in the regression gate (migration 0010, ADR-020).
- [x] Added the frozen L1b decomposed scorer as an opt-in (ADR-021); original mode remains available.
- [x] Preserved prompt and aggregation parity for all 72 valid check combinations.
- [x] Extended CI to exercise the actual Action: unchanged synthetic agent passes, injected loop fails.
- [x] Corrected stale claims; documented the current thin-service architecture.
- [x] Full Python suite: **786 passed, 0 failed**, including slow tests, 288.15 seconds.
- [x] React: **21 passed**, production build passes.
- [x] Ruff, formatting, lockfile, workflow/schema lint, Compose configuration and wheel build pass.
- [x] Frozen L1b inputs/script hashes unchanged; wheel contains the new scorer and prompt.
- [x] Hosted CI [37825307927](https://github.com/hashithhh/ledger/actions/runs/37825307927): all jobs pass; Python 779 passed / 7 deselected, web 21 passed/build, container + Compose smoke pass, and actual synthetic Action pass/regression checks.
- [x] Added the Ledger-side Nexus query bridge (18 contract tests).
- [x] Added and published the manual Nexus workflow in Nexus (`6838335`); live services/secrets and a reviewed suite are still required.

Tests used an isolated native PostgreSQL 16.2 cluster on Windows (locale C, durability defaults,
shared_buffers 16 MB, loopback port 55433). These timings are not L6 and are not comparable with
the old low-memory/fsync-off sessions. A pre-change baseline reproduced 12 failures/550 passes
with 6 slow tests deselected; the prepared fix checkout separately passed all 743 tests.

## Evidence and owner participation (2026-10-09 table, with later scope updates)

| Item | What remains |
|---|---|
| Personal ownership | Done 2026-12-15 by the owner's own explanations (written + live quiz); see the progress model above. Integrating AI-written fixes never counted. |
| P0 question set | Complete. The owner-authored set is in `workloads/p02.json` at freeze commit `ee6b16d`. |
| L1 final / ADR-006a | In progress, not yet measured. ADR-006a was accepted on 2026-11-26, provisional until L3; its validity is still gated by real labelled turns (L3). The default is not a new measurement. |
| L2 | In progress, not yet measured. At least 200 Nexus scripted turns over chosen real documents. |
| L3 | In progress, not yet measured. At least 50 unseen real turns, labelled blind by the owner before scorer output. |
| L5b (stochastic Nexus) | DESCOPED 2026-12-04 (owner): not measured. The existing L5 and L5b measurements use a deterministic agent and judge. |
| L6 | DESCOPED 2026-12-04 (owner): not measured. This repo's synthetic Action test is a separate verification. |
| L9, L10 | DESCOPED 2026-12-04 (owner): not measured. |
| Nexus workflow | Ledger example and runbook are committed; manual workflow is published in Nexus at `6838335`. Configure live services/secrets and a reviewed task-completion suite, then dispatch it. Application code is untouched. |
| Public release | Repository made public on 2026-12-14 with L2, L3 and L1 final in progress. No history rewrite (decision D1). The owner-specific identifier search (issue #12) is still open. |

The new [Nexus bridge/runbook](runbooks/nexus-gate.md) removes the request-format blocker without
changing Nexus application code. The synchronous API still omits tool/context evidence; use
task-completion-only suites with this bridge.

Use [the L2/L3 runbook](runbooks/L2-L3-preflight-run6.md) for data preparation, and
[the owner adoption sheets](review/adoption/ADOPTION-ORDER.md) for the personal learning requirement.
Dedup folding stays off; metadata-only storage stays the default; no failed measurement is relabelled.
