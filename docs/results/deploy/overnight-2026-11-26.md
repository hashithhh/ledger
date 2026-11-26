# Overnight run, 2026-11-26 (02:17 to 03:35 IST, owner asleep)

One session on the owner's laptop, `~/projects/Ledger-deploy`: AMD Ryzen 7 7735HS (16 CPUs), 14,772 MiB
RAM, kernel 7.0.0-44-generic, kind cluster `ledger` (Argo CD v3.6.3, Prometheus 30.0.1 chart, Grafana
14.6.0 chart, from `deploy/terraform`). Every experiment ran in its own namespace, one at a time, and
removed it afterwards. `~/projects/Ledger` stayed at `57203d6`. Nothing was merged.

Start state: #30-#33 and #35 merged, #34 open; `deploy/layer` head `f24f727`, CI run 45690241376 with
every job green including `publish-image`
(https://github.com/hashithhh/ledger/actions/runs/45690241376); both token files present, mode 600.

## Verdicts

| Item | Verdict | Evidence | PR | CI |
|---|---|---|---|---|
| O1 GitOps apply | **BLOCKED (owner)**: apply OK (3 resources), but Argo CD cannot read the repo | `docs/results/deploy/d4-gitops-apply-20261125T204913Z.txt` (in this PR) | none (blocked) | - |
| O2 worker scrape (4.17) | **PASS** (run 3) | `docs/results/deploy/d3-laptop-worker-scrape-20261125T211301Z.txt` | #36 | https://github.com/hashithhh/ledger/actions/runs/45702558210 (green) |
| O3 OTel collector (4.16) | **PASS** (run 3) | `docs/results/deploy/d1-otel-collector-20261125T212537Z.txt` + `.json` | #37 | https://github.com/hashithhh/ledger/actions/runs/45704470885 (green) |
| O4 k8s crash safety (L7 analogue) | **FAILED: no valid verdict** (runs 2 and 3 INCOMPLETE); 0 lost, 0 double-scored in both | `docs/results/deploy/k8s-chaos-20261125T214210Z.txt` + `.json` | #39 | see the PR (pending when this was written) |
| O5 k8s load (4.7 analogue) | **measured, no target** | `docs/results/deploy/k8s-load-20261125T215506Z.txt` + `.json` | #40 | see the PR (pending when this was written) |
| O6 docs | **DONE** | README Deploy section, CI header | #38 | https://github.com/hashithhh/ledger/actions/runs/45706897967 (green) |
| O7 autoscale (4.15) | **NOT RUN** (skipped, see judgement call R7) | - | - | - |
| O8 report | this file | - | this PR | - |
| 4.14 Argo CD GitOps | **NOT RUN**: blocked by O1, then needs #34 merged | - | - | - |

Each PR's evidence files and pre-registration live on that PR's branch. The paths above resolve once
the PR is merged.

## O1: why it is blocked

`terraform apply ... -var enable_gitops=true` succeeded (`helm_release.ledger_app`,
`kubernetes_secret_v1.argocd_repo`, `kubernetes_secret_v1.ghcr_pull`). The Application never left
`sync.status=Unknown`: Argo CD's repo-server gets "authorization failed: Write access to repository not
granted" on every `list refs`. The same 403 reproduces outside Argo CD with `git ls-remote` using
`~/.config/ledger/argocd-repo.token` (a fine-grained PAT; the token was never printed). The repository
is private. The GHCR pull token works: token exchange OK, and the manifest of
`ghcr.io/hashithhh/ledger:f24f727...` answers HTTP 200. Nothing was deployed in namespace `ledger`.
Likely cause (UNVERIFIED): the fine-grained token does not include `hashithhh/ledger`, or lacks
Contents: Read.

## O2-O5: what happened, run by run

Every measurement was pre-registered in its own file
(`docs/results/deploy/overnight-preregistration-<item>.md`, judgement call R1), committed before the
first run. Each fix and the next run's pre-registration were committed before that run. At most three
runs per item.

- **O2.** Run 1 incomplete: the harness's parser raised a SyntaxError under Python 3.14, hidden by
  `2>/dev/null`. Run 2 invalid: the `[5m]` range still held run 1's pod series, and the verdict came
  from that pod. Run 3 PASS on its own pod: two scraped samples 30 s apart, heartbeat advanced.
- **O3.** Run 1 FAIL: Jaeger v2.21.0 removed the v1 query HTTP API (jaegertracing/jaeger#9260), so
  every query got a 404. Run 2 FAIL: the port-forward exited (cause UNVERIFIED; its stderr was
  discarded). Run 3 PASS: services `ledger-api` and `ledger-worker`; 5 `POST /v1/traces` spans; 20
  `ledger.job` spans, all with `ledger.job.scorer`; no `/healthz` or `/metrics` operation.
- **O4.** Run 1 NOT RUN: `helm --set-string` split `LEDGER_SCORERS` on its comma. Runs 2 and 3
  INCOMPLETE, both 39/40 kills during a non-empty backlog (kill 1 at backlog 0). Both runs: 0 lost,
  0 double-scored, 0 done-unscored, all ~30,000 jobs `done`, 0 dead. **Every job had `attempts = 1`.**
  No job was re-claimed, so the lease-expiry path was not exercised. In run 3, 15/40 victims held a
  lease just before deletion. Whether those jobs finished under the worker's SIGTERM handling or in
  the read-to-delete gap is UNVERIFIED. What would make a valid run is in the PR. It changes the
  owner's design, so it is the owner's call.
- **O5.** One run per configuration, no target. 1 API + 1 worker: 89.3 req/s (268.0 turns/s), p50
  185.4 ms, p95 258.6 ms, 131.7 jobs/s. 2 API + 2 workers: 84.8 req/s, p50 195.6 ms, p95 304.4 ms,
  118.5 jobs/s. 1500/1500 created and 0 dead in both. Not comparable with the compose numbers
  (different setup).

## Judgement calls

- R1. One pre-registration file per item instead of one shared file. Independent PRs that each create
  the same file would conflict, which breaks "PRs must not depend on each other".
- R2. O1 is a deploy step, not a measurement. Its pass condition came from the owner's prompt, so it
  has no separate pre-registration commit.
- R3. O1's Terraform writes Secret `ghcr-pull` into namespace `ledger`. That is the owner's own
  prescribed command, so it is not counted as a by-hand write. `deploy/argocd/field_managers.py` checks
  only deploy, sts, svc, cm and job, so Secrets do not affect the 4.14 verdict.
- R4. A blocked item gets no PR of its own. O1's evidence is committed here instead.
- R5. O6 adds no measurement rows. The overnight evidence is on other unmerged branches, and citing it
  would make O6 depend on them.
- R6. O4 kept the owner's kill method (`kubectl delete pod --grace-period=0 --force`), even after
  run 2 showed it never interrupted a held lease.
- R7. O7 is allowed "only if O1-O6 are DONE or BLOCKED". O4 is FAILED, so O7 was not started.
- The resume line names `scratchpad/overnight.md`, which did not exist. The queue text was saved there
  verbatim (git-ignored) so the resume works.

## UNVERIFIED

- O1: why GitHub rejects the repo token (token settings not visible from here).
- O3 run 2: why the port-forward exited.
- O4: why 15 kills of lease-holding victims produced no re-claim.
- O5: what limits throughput (no CPU metrics), and how load split across 2 API pods.
- The O1 poll log has a 9-minute gap (20:50-20:59Z). The laptop likely suspended.

## Left as found / not mine to change

- `deploy/terraform/ledger-config` (the kind kubeconfig, with a client key, mode 600) is still not
  covered by `.gitignore`. It was never committed.
- A local, unpushed commit `1484809` (run 4 write-up from the previous loop) sits on branch
  `deploy/results-laptop-2`. Untouched.
- The Argo CD Application `ledger` stays in its ComparisonError state until the token is fixed. It is
  harmless (nothing deployed).

- After O3 run 3, a `kubectl port-forward` into the deleted `ledger-otel` namespace was still running.
  The harness started it through a shell function, so its cleanup killed the wrong PID. The process was
  killed, and the harness was fixed on #37's branch (commit `747d211`, measurement unaffected).

## End state

Namespaces `ledger-scrape`, `ledger-otel`, `ledger-chaos` and `ledger-load` are gone. The kind
cluster `ledger` is up with `argocd`, `monitoring` and `ledger`.
