# Release-readiness truth audit

Audited against `main` at `6f045b6` (merge of PR #50), 2026-11-26. Files: README.md, docs/writeup.md,
docs/architecture.md, docs/progress.md, CONTRIBUTING.md. One row per factual claim. Verdicts:
TRUE (matches the source), STALE (was true, no longer), FALSE (never true or contradicted), UNVERIFIED
(could not be checked from the repo or `gh api`). Omissions that make a section read as current when it
is not are listed as STALE.

Sources used most often: `docs/results-ledger.md` (RL), `docs/results/deploy-layer-2026-11-22.md` (DL),
`docs/results/deploy/overnight-2026-11-26.md` (ON), ADRs under `docs/adr/`.

## README.md

| # | Claim | File:line | Source checked | Verdict |
|---|---|---|---|---|
| R1 | Prior-art statements about Langfuse, Braintrust, LangSmith, MLflow, Phoenix, Weave, Opik, Promptfoo | README.md:5-7, 24-31 | docs/adr/008-claim-prior-art-narrow-the-wedge.md (sweep of 2026-09-29); not re-fetched | TRUE (as ADR-008 records; kept as written) |
| R2 | Human must approve each case with a written expected behaviour; CI gate exits non-zero on regressions | README.md:9-11 | docs/adr/005-*.md; docs/adr/019-exit-code-contract.md | TRUE |
| R3 | Gate shown only on synthetic data: 5/5 (L5), 1/5 metadata-only (L5c); synthetic three-case Action test on GitHub | README.md:12-14 | RL:38, RL:49, RL:56; CI run 37824388429 conclusion=success (gh api) | TRUE |
| R4 | Dedup is not a Ledger feature; folding off; L4, L4c fired; L4b passed only with a designer leak | README.md:30 | docs/adr/017-dedup-default-off.md:3; RL:35, RL:41, RL:42 | TRUE (rule 7) |
| R5 | Judge noise published; validity (L3) not measured; no code gates on it | README.md:31 | RL:43-46; no L3 row in RL | TRUE |
| R6 | turn_id = hash(project, trace_id, turn_index); 429 when saturated | README.md:37 | docs/architecture.md:21; docs/adr/009-*.md; docs/adr/010-*.md | TRUE |
| R7 | API key stored as SHA-256 | README.md:39 | docs/architecture.md:23 | TRUE |
| R8 | Four scorers, two LLM and two programmatic | README.md:44-45 | src/ledger/scorers/__init__.py:9-13, 26-32 | TRUE |
| R9 | Quick-start commands and `/ui/` | README.md:56-60 | docker-compose.yml:12-13 | TRUE |
| R10 | Content storage off by default (ADR-013); metadata-only promotion needs a replay input, else 409 | README.md:63-66 | docs/adr/013-run-a-case-tradeoff-options.md:3 | TRUE |
| R11 | "its tests pass (10 tests, full suite 2026-10-02)" | README.md:66 | tests/test_replay_input.py has 9 test functions today; the 2026-10-02 count is not recorded in RL | UNVERIFIED; fixed in e5ee01f |
| R12 | L5c caught 1 of 5 | README.md:66-67 | RL:49 | TRUE |
| R13 | `pip install .` needs only httpx | README.md:69 | pyproject.toml:9 | TRUE |
| R14 | Compose and Helm default task completion to decomposed; library default `original`; ADR-006a accepted 2026-11-26, provisional until L3 | README.md:90-93 | docker-compose.yml:13; deploy/helm/ledger/values.yaml:24; src/ledger/config.py:45; docs/adr/006a-decomposed-task-completion-default.md:3 | TRUE (rule 7) |
| R15 | LLM scorers need LEDGER_SCORERS=task_completion,groundedness (programmatic by default) | README.md:93 | docker-compose.yml:12; deploy/helm/ledger/values.yaml:23 | TRUE |
| R16 | Noise measured on synthetic turns; correctness unmeasured | README.md:97-98 | RL:46 | TRUE |
| R17 | Nexus: no tool calls, tool_call_correctness and path_efficiency not measured on Nexus (owner decision 2026-11-26, option A) | README.md:103-106 | PR #45 (merged 2026-11-26T07:56:52Z), docs/review/proposed/nexus-tool-calls-gap-decision.md | TRUE (rule 7) |
| R18 | Action exercised on GitHub against a synthetic suite; run 37824388429 | README.md:117-121 | RL:55; gh api run 37824388429 conclusion=success | TRUE |
| R19 | CI `image-and-compose-smoke` runs scripts/compose_smoke.sh (healthz 200/503/200, worker survives) | README.md:127-130 | .github/workflows/ci.yml:58, 63 | TRUE |
| R20 | Helm: image.tag required; one existing Secret; never generates a password | README.md:134-137 | deploy/helm/ledger/templates/_helpers.tpl:23, 27 | TRUE |
| R21 | Migrations in an init container, not a hook Job | README.md:138-141 | deploy/helm/ledger/templates/api-deployment.yaml:34-35; worker-deployment.yaml:37; DL run 2 | TRUE |
| R22 | Readiness /healthz, liveness TCP, scrape annotations, dashboard ConfigMap | README.md:142-143 | api-deployment.yaml:23, 54-60; grafana-dashboard.yaml:1-8 | TRUE |
| R23 | 4.12 chart in CI; 4.13 laptop install with `helm test` Succeeded | README.md:144-147 | DL:76, DL:175; docs/results/deploy/d2-helm-ci-2026-11-25.txt; d3-chart-smoke-20261125T192539Z.txt | TRUE |
| R24 | 4.18 Terraform apply in CI; RAM gate on the laptop, stage 3 one manual retry | README.md:149-158 | DL:108, DL:173 | TRUE |
| R25 | Argo CD tracks deploy/layer with `$ARGOCD_APP_REVISION`; publish-image only on a deploy/layer push after the test jobs; maxUnavailable 0 | README.md:160-165 | deploy/argocd/ledger-app.yaml:20, 25; .github/workflows/ci.yml:356-358; api-deployment.yaml:12 | TRUE |
| R26 | "Not shown yet: the end-to-end flow on the owner's cluster ... that evidence does not exist yet" (4.14) | README.md:166-168 | docs/results/deploy/d4-gitops-20261126T061835Z.txt:1-39 ("Verdict: 4.14 DONE"; sync revision = merge SHA c7f6945; API image tag = merge SHA) | STALE; fixed in e5ee01f |
| R27 | Deploy section omits 4.16 (OTel collector, PASS), 4.17 (worker scrape, PASS), 4.15 (autoscale, NOT RUN), O4 (no valid verdict), O4b (pre-registered, not run), O5 (k8s load, measured) | README.md:123-168 | ON:17-24; docs/results/deploy/d1-otel-collector-20261125T212537Z.txt; d3-laptop-worker-scrape-20261125T211301Z.txt; k8s-load-20261125T215506Z.txt; PR #39 and PR #51 open (gh api) | STALE (omission); fixed in e5ee01f |
| R28 | Measurement rows L1-L7 and Load | README.md:178-190 | RL:34-49 | TRUE |
| R29 | Measurements table omits the performance gate: pre-registered, L8/L9/L10 not measured, L8 session 1 of 2026-11-26 an excluded attempt | README.md:176-190 | docs/results/perf-gate-preregistration.md:3; docs/results/perf-gate-amendment-6-intercool.md:3, 87-90; no L8/L9/L10 row in RL | STALE (omission); fixed in e5ee01f |
| R30 | "What is not shown" list | README.md:196-215 | RL; ADR-006a:3; ADR-017:3 | TRUE |
| R31 | Owner implementation fixes integrated; 12 previously failing cases covered | README.md:209-210 | RL:53, RL:54 (768 passed / 0 failed, 2026-10-08) | TRUE |
| R32 | No "production traces" claim | README.md:213, 226 | rule 7; RL:11 | TRUE |
| R33 | Repository table, Apache-2.0 | README.md:230-247 | LICENSE:2-3; pyproject.toml:6 | TRUE |

## docs/writeup.md

| # | Claim | File:line | Source checked | Verdict |
|---|---|---|---|---|
| W1 | Dated 2026-09-30, updated 2026-10-01 | docs/writeup.md:3 | later status changes (W3, W6) are not reflected | STALE; fixed in 26cad02 |
| W2 | What was built (ingest, queue, scorers, cases, review, gate) | docs/writeup.md:9-19 | docs/architecture.md:21-46 | TRUE |
| W3 | "The Action is linted but has never run on GitHub (no remote)." | docs/writeup.md:20-21 | gh api runs 37824388429 and 37825307927, both success (RL:55, RL:56) | FALSE (now); fixed in 26cad02 |
| W4 | Measurement table L7, L4, L4b, L4c, L5, L5b, L5c, Load, L1, L1b | docs/writeup.md:32-42 | RL:34-49 (L7 kill = TerminateProcess; load hardware Ryzen 7 7735HS, Docker 16 CPUs / 7.4 GiB) | TRUE |
| W5 | L6 "owner: needs real CI (no remote)" | docs/writeup.md:45 | the remote exists and CI runs; L6 is still not measured (no L6 row in RL) | STALE; fixed in 26cad02 |
| W6 | "The pre-registered consequence ... is drafted as ADR-006a, Proposed." | docs/writeup.md:71 | docs/adr/006a-decomposed-task-completion-default.md:3 (ACCEPTED, PROVISIONAL UNTIL L3, 2026-11-26) | STALE; fixed in 26cad02 |
| W7 | L4 narrative: folding switched off (ADR-017) | docs/writeup.md:49-58 | ADR-017:3 | TRUE (rule 7) |
| W8a | Bugs found: worker waits out DB outages with capped backoff; Compose defaults to programmatic scorers; L7 harness runs the base interpreter | docs/writeup.md:83-89 | src/ledger/worker.py:85; docker-compose.yml:12; src/ledger/bench/l7.py:97-105 | TRUE |
| W8b | "Abbreviations are off in every CLI." | docs/writeup.md:92-93 | `allow_abbrev=False` is set in 13 modules, including every one with `--api-key-env` (adapters/nexus.py, bench/load.py, cli.py, workload.py), but not in admin.py:116, perf_host_linux.py:591, perf_runners.py:524, 609, 656, 1103 | FALSE; fixed in 26cad02 |
| W8c | Re-running a workload label now replays (deterministic payloads) | docs/writeup.md:90-91 | RL:51 (L2 dry run: re-run 208 replayed, 0 conflicts) | TRUE |
| W9 | Nexus manifests carry no tool calls; tool-call correctness not measured on Nexus | docs/writeup.md:100-102 | PR #45 option A; docs/notes/nexus-tool-call-gap.md | TRUE (rule 7; path_efficiency not named) |
| W10 | Nothing is production traffic | docs/writeup.md:99 | rule 7 | TRUE |
| W11 | "CI has never run." | docs/writeup.md:113 | gh api run 37825307927 success | FALSE (now); fixed in 26cad02 |

## docs/architecture.md

| # | Claim | File:line | Source checked | Verdict |
|---|---|---|---|---|
| A1 | Thin service: FastAPI, Postgres, workers, review queue, CLI/Action | docs/architecture.md:3-19 | README.md:35-52 | TRUE |
| A2 | Trace identity, keys hashed, judge credentials from env | docs/architecture.md:21-24 | src/ledger/config.py; ADR-009 | TRUE |
| A3 | Queue: SKIP LOCKED, leases, retries, dead jobs | docs/architecture.md:26-28 | docs/adr/011-queue-lease-retry-and-dead-letter.md; RL:34 | TRUE |
| A4 | Four dimensions; path efficiency uses an expected step count | docs/architecture.md:30-32 | src/ledger/scorers/__init__.py | TRUE |
| A5 | "The frozen L1b task-completion implementation is opt-in (ADR-021)." | docs/architecture.md:32-33 | docker-compose.yml:13 and values.yaml:24 default to decomposed; ADR-021:3 superseded in part; ADR-006a:3 | STALE; fixed in e2fd058 |
| A6 | Content off by default; no retention; folding off | docs/architecture.md:35-38 | ADR-013; ADR-017:3 | TRUE |
| A7 | Run snapshots; changed scorer version is an infrastructure error (ADR-020) | docs/architecture.md:44-46 | docs/adr/020-pin-replay-scorer-version.md | TRUE |
| A8 | Nexus application code unchanged; manifests record no per-turn tool calls | docs/architecture.md:48-50 | local Nexus checkout: `git diff --ignore-cr-at-eol` on apps/ is empty (line endings only); PR #45 option A | TRUE |
| A9 | No measurement is production traffic | docs/architecture.md:50-51 | rule 7 | TRUE |

## docs/progress.md

| # | Claim | File:line | Source checked | Verdict |
|---|---|---|---|---|
| P1 | Title "Ledger progress — 2026-10-09 IST", "current repository snapshot" | docs/progress.md:1-3 | main now includes the deploy layer and perf-gate work (PR #50, 6f045b6) | STALE; fixed in 45c69a0 |
| P2 | Session checklist (fixes, ADR-020, ADR-021, CI run 37825307927, 786 passed) | docs/progress.md:8-21 | RL:54, RL:56; gh api run 37825307927 success | TRUE (historical) |
| P3 | "Added the Ledger-side Nexus query bridge (18 contract tests)" | docs/progress.md:20 | `pytest --collect-only tests/test_nexus_agent.py`: 18 collected | TRUE |
| P4 | Nexus workflow published at 6838335 | docs/progress.md:21, 39 | Nexus `git log 6838335`: "ci: add manual Ledger regression gate", on Nexus main | TRUE |
| P5 | "L1 final / ADR-006a: shipping-scorer validity/default decision remains gated" | docs/progress.md:34 | ADR-006a:3 (accepted, provisional until L3); Compose/Helm default decomposed | STALE; fixed in 45c69a0 |
| P6 | L2 not run | docs/progress.md:35 | no L2 row in RL; scripts/l2_question_set.py exists; workloads/ has no p02 set | TRUE (wording "this session" is stale) |
| P7 | L3, L5/L5b realism, L6 still open | docs/progress.md:36-38 | RL | TRUE |
| P8 | Repository private | docs/progress.md:40 | gh api repos/hashithhh/ledger visibility=private | TRUE |
| P9 | No status for the deploy layer (4.12-4.18) or the performance gate | docs/progress.md:28-40 | DL; ON; perf-gate-preregistration.md:3; amendment-6:87-90 | STALE (omission); fixed in 45c69a0 |

## CONTRIBUTING.md

| # | Claim | File:line | Source checked | Verdict |
|---|---|---|---|---|
| C1 | `uv sync --frozen --extra server --group dev`, then pre-commit; gitleaks-staged needs gitleaks 8.30.1; CI runs the hooks and a full-history scan | CONTRIBUTING.md:1 | pyproject.toml:32-33 (dev group); .pre-commit-config.yaml:14-22; .github/workflows/ci.yml:112, 123 | TRUE |

## Counts

| Verdict | Rows |
|---|---|
| TRUE | 51 |
| STALE | 10: R26, R27, R29, W1, W5, W6, A5, P1, P5, P9 |
| FALSE | 3: W3, W8b, W11 |
| UNVERIFIED | 1: R11 |

65 rows. Fixed: 14 of 14 non-TRUE rows (table below).

## Fixes

| Rows | Fixed in | What changed |
|---|---|---|
| R11, R26, R27, R29 | e5ee01f | README: replay-input test count replaced by the test file; 4.14 evidence recorded; 4.15-4.17, O4, O4b, O5 listed; L8-L10 row added (not measured) |
| W1, W3, W5, W6, W8b, W11 | 26cad02 | writeup: update note; the Action has run on GitHub (synthetic); L6 condition; ADR-006a accepted provisionally; abbreviations off in the CLIs that take `--api-key-env`; this repo's CI runs (not L6) |
| A5 | e2fd058 | architecture: Compose/Helm default to the decomposed scorer; library default `original` |
| P1, P5, P9 | 45c69a0 | progress: dated status section for 2026-11-26; ADR-006a and L2 rows corrected; the 2026-10-09 snapshot labelled as such |

Rule 7 after the fixes: no dedup claim (R4); ADR-006a provisional until L3 (R14, W6, A5, P5);
tool_call_correctness and path_efficiency not measured on Nexus (R17, P9); no "production traces"
claim (R32, W10, A9).

## Public-release report (report only, nothing changed)

Scanned with `git grep` over tracked files on this branch, 2026-11-26.

| Check | Result |
|---|---|
| `gmail` | 2 hits, both prose about commit metadata, no address: docs/review/publish-readiness-scan.md:33, docs/runbooks/first-push-and-ci.md:125 |
| `hashithalakunta` | 0 hits |
| `/home/` | 0 hits |
| `C:\Users` | 7 hits, all `C:\Users\hashi\...`: src/ledger/perf_runners.py:152, :1133, :1136 (`--ollama-exe` defaults); probe/v3/tools/groq_resume_loop.sh:5; probe/v3/tools/groq_resume_loop_v2.sh:6; docs/results/perf-gate-linux-port-audit-2026-11-11.md:115; docs/results/run8b-gate4.md:230 |
| Phone-number-like strings | 8 regex hits, none a phone number: nvidia-smi microsecond counters (docs/results/evidence/linux-probe-20261111/loaded-20261111T210500/nvidia-q.txt:105, :107; loaded-20261111T212811/nvidia-q.txt:105, :107), 8589934592 (2^33) in both ollama-journal-run.txt (:243, :811), nanosecond durations in both req/cold.ndjson (:359) |
| Local user name in evidence | the host/user `hashithhh` appears in docs/results/evidence/linux-probe-20261111/*/ollama-journal-run.txt (for example loaded-20261111T210500/ollama-journal-run.txt:243) |
| Commit metadata | author/committer emails on `origin/main` history: 379 at gmail.com, 116 at users.noreply.github.com, 31 at github.com, 2 at anthropic.com (domains only; addresses not printed). History is not rewritten (owner decision D1) |
| README first paragraph states the corrected claim | Yes: README.md:5-16 names the prior art, claims an auditable and measured loop, says the gate is shown only on synthetic data (5/5 L5, 1/5 L5c), and makes no dedup claim |
| LICENSE | present (Apache-2.0, LICENSE:2-3; pyproject.toml:6) |
| Remote branches fully merged into main | merged: chore/ignore-kubeconfig, decisions/2026-11-26, deploy/gitops, deploy/gitops-evidence, deploy/helm-chart, deploy/layer, deploy/observability, deploy/results-4.14, deploy/results-laptop, deploy/terraform, docs/amendment-6-followup, fix/evidence-managed-fields, fix/l8-intercool, fix/l8-intercool-unload, fix/run9-model-export-order, fix/run9-modelfile-parameter-order, fix/run9-rehearsal-contract, integrate/main-2026-11-26, overnight/docs, overnight/k8s-load, overnight/otel-collector, overnight/report, overnight/worker-scrape, perf-gate-build, perf-gate-proposed, perf/linux-deny-list. Not merged: deploy/o4b-k8s-sigkill (9 commits ahead, PR #51), overnight/k8s-chaos (4 commits ahead, PR #39) |
| Issues blocking the public flip | #12 open ("Identifier scan with the owner's list; record the 2026-11-12 scan in the repo"); #18 open ("Protect main and perf-gate-build after the flip to public") |
| Visibility | private (`gh api repos/hashithhh/ledger`) |

## Update after #51, #53 and #54 (2026-11-27, Claude cloud session)

`main` merged in. R27 and R29 re-checked against the new files: O4b now ended INCOMPLETE
(`docs/results/deploy/k8s-sigkill-20261126T151846Z.txt`, `preregistration-o4b-k8s-sigkill.md` outcome section), and
L8 sessions are recorded in `docs/results/l8-sessions.md` (#54). README.md and docs/progress.md now cite those files
instead of "O4b not run" and "the first L8 session is an excluded attempt". L8 counts are not written into prose,
so the docs stay true as sessions land; `l8-sessions.md` is the single source.
