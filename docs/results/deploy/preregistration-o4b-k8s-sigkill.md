# Pre-registration: O4b, crash safety on Kubernetes with SIGKILL mid-job (vault L7 analogue)

Status: **owner-approved design (2026-11-26, chat), written and committed before any run.**
Supersedes O4 (`overnight-preregistration-o4-k8s-chaos.md`), which ended with no valid verdict after
three runs: every job had `attempts = 1`, so the lease-expiry path was never exercised on Kubernetes.
O4's records stay unchanged.

## What O4b must show that O4 could not

A worker that dies **abruptly while holding a lease** loses nothing and double-scores nothing:
its job becomes claimable after the visibility timeout, another worker re-claims it
(`attempts` 2 or more) and finishes it exactly once.

## Setup

- Where: a kind cluster on a GitHub-hosted `ubuntu-latest` runner (workflow
  `.github/workflows/k8s-chaos.yml`), **not** the owner's laptop. Runner hardware is recorded.
- Ledger chart from the run's commit (image built on the runner, `kind load`ed): 1 API,
  3 workers (`worker.replicas=3`), bundled Postgres, namespace `ledger-chaos`.
- Scorer: `task_completion` only, `LEDGER_TASK_COMPLETION_MODE=original` (the FAKE judge answers in
  the original scorer's format; the decomposed default of ADR-006a is not what is tested here).
- Judge: the FAKE judge `python -m ledger.bench.fake_judge_server` as a Deployment + Service in the
  same namespace, same image. Each call waits uniform(2, 4) s, then returns a valid judgement.
  Never a real model. Its only job is to make a job last seconds, so a kill lands mid-job.
- Lease and retry settings, stated: `LEDGER_VISIBILITY_TIMEOUT_S=10` (> the 4 s maximum judge
  delay, so a live worker's lease never expires), `LEDGER_MAX_ATTEMPTS=5`, `LEDGER_RETRY_BACKOFF_S=5`,
  `LEDGER_JUDGE_TIMEOUT_S=30`, `LEDGER_COLD_START_MIN_SAMPLES=0`.
- Project `chaos` is created with `--store-content`: `task_completion` needs turn content, and a
  metadata-only project (the ADR-013 default) gets no jobs (found by smoke 1, which enqueued nothing).
- Workload: SYNTHETIC traces, `python -m ledger.bench.load` run inside the API pod (key on stdin),
  in waves of **50 traces x 2 turns = 100 jobs**: a wave is ingested whenever the backlog (queued +
  running jobs) is below 100, from before the first kill until the 40th kill; then ingest stops.
  (Edited before any run, 2026-11-26: one 600-job batch could drain before 40 kills, because
  restarted containers wait in CrashLoopBackOff and the kill clock would starve.)
- Kill phase cap: 3600 s. If 40 confirmed kills are not reached by then, the run is INCOMPLETE.

## Kill method

Every `uniform(5, 10)` s (seed 1): read, in one read-only transaction, the backlog and the `running`
jobs per worker pod (`locked_by` = `<pod hostname>:<pid>`, `src/ledger/worker.py`). Pick at random
one Running worker pod that holds at least one lease; if none does, wait and re-read (no kill).
Find its `worker` container's PID on the kind node (`crictl inspect` → `info.pid`) and run
`kill -9 <pid>` on the node (`docker exec <node> kill -9 <pid>`). SIGKILL cannot be trapped, so the
worker's SIGTERM handler (graceful stop after the current job) cannot run. kubelet then restarts the
container in the same pod. Recorded per kill: time, pod, backlog, the victim's leased job ids,
the container's restart count before and after, and its last termination exit code.

40 kills. After the 40th, the harness waits up to 900 s for the backlog to reach 0, then reads the
outcome with read-only SQL through the API pod.

## Definitions (over the turns of the experiment's project; counting in `scripts/k8s/chaos.py`, unit-tested)

- lost = turns x 1 scorer - jobs in state `done` or `dead` (missing rows and jobs still queued or
  running count as lost). Dead-lettered jobs are not lost and are reported with their reasons.
- double-scored = score rows beyond one per (turn_id, scorer, scorer_version) (0 by construction:
  `UNIQUE (turn_id, scorer, scorer_version)`, reported anyway).
- done_unscored = `done` jobs with no score row.
- confirmed kill = the victim container's restart count went up and its last termination exit
  code is 137 (SIGKILL).
- re-claimed job = a job that ends `done` with `attempts >= 2`.
- interrupted job = a job id the victim held just before its kill.

## Preconditions (otherwise INCOMPLETE: neither pass nor fail)

1. At least 40 confirmed kills whose victim held at least one lease just before the kill.
2. At least 600 turns ingested.
3. **At least 20 re-claimed jobs** (the lease-expiry path was exercised; O4's gap).

## Verdict

PASS only if lost = 0, double-scored = 0 and done_unscored = 0, with all preconditions met.
FAIL otherwise, including when the backlog does not reach 0 within 900 s (those jobs count as lost).
Also reported, without a target: interrupted jobs and how each ended (state, attempts), the
attempts histogram, dead letters and reasons, kill timeline, kill-phase and drain seconds.

## Runs

- **Smoke runs are not verdicts.** On pull requests the workflow runs a reduced smoke
  (`--smoke`: 3 kills, at least 60 turns, at least 1 re-claimed job) only to check the harness works.
  Their files are CI artifacts, never committed as results, and say SMOKE in the first line.
- **The verdict run:** the first full run started by `workflow_dispatch` on `main` after this
  pre-registration is merged. Its report file is the O4b verdict and is committed unchanged.
- If the verdict run hits a harness error (no verdict computed), at most two harness fixes are
  allowed, each recorded here before the next run, criteria unchanged. Then O4b stops.

## What a PASS will and will not show

It shows the queue's lease, fencing and retry logic survive abrupt worker death on Kubernetes
with seconds-long jobs, at 3 workers and 600 jobs, on one CI runner. It does not show behaviour with
a real judge, under node loss, network partitions or Postgres failover, or at production scale.

## Outcome (appended 2026-11-26 after the verdict run; criteria above unchanged)

Verdict run: `workflow_dispatch` on `main` at `bcea386`, GitHub run 45847661333. Report committed unchanged:
`k8s-sigkill-20261126T151846Z.txt` / `.json`.

**Verdict: INCOMPLETE** (precondition 1 not met: 19 counted kills, 40 required). Every other precondition and
every check held: 1,600 turns, 40 re-claimed jobs (attempts ≥ 2), lost 0, double-scored 0, done_unscored 0,
dead 0, backlog drained in 207 s. Of the 18 interrupted jobs, 17 ended `done` at attempts ≥ 2 and 1 at
attempts 1 (the job finished between the lease read and the kill).

**Cause (harness, found after the run):** a kill counted only if the container's restart was seen within 120 s
(`wait_restart`). kubelet's CrashLoopBackOff grows to 300 s, so from kill 10 on most restarts landed after the
window (logged as `restarts N->N`; the next kill on the same pod shows the higher count). The kills landed; the
confirmation window was shorter than Kubernetes' restart back-off. This is a verdict run that returned INCOMPLETE,
not a harness error with no verdict, so the "two harness fixes" allowance does not apply: **O4b ends INCOMPLETE.**
Any rerun is a new pre-registration (O4c), the owner's call.
