# Pre-registration: O4, crash safety on Kubernetes (vault L7 analogue)

Committed before the run. One run; the result is reported against these criteria unchanged.

Setup: kind cluster `ledger` on the owner's laptop, namespace `ledger-chaos` (removed afterwards).
Ledger chart from this commit's checkout (image built locally, `kind load`ed): 1 API, 3 workers
(`worker.replicas=3`), bundled Postgres. Programmatic scorers only, no judge
(`LEDGER_SCORERS=tool_call_correctness,path_efficiency`). Lease and retry settings, stated:
`LEDGER_VISIBILITY_TIMEOUT_S=10` (a killed worker's job becomes reclaimable after 10 s),
`LEDGER_MAX_ATTEMPTS=5` and `LEDGER_RETRY_BACKOFF_S=5` (both the defaults).

Harness: `scripts/k8s/chaos.py` (stdlib + kubectl + helm), counting logic unit-tested in
`tests/test_k8s_chaos.py`. SYNTHETIC traces are ingested in waves of 100 traces x 2 turns with the
existing harness `python -m ledger.bench.load --drain-timeout 0`, run inside the API pod (key over
stdin); a wave is skipped while more than 4000 jobs are queued or running. Meanwhile, every
`uniform(5, 15)` s (seed 1), one random Running worker pod is deleted with
`kubectl delete pod --grace-period=0 --force`; the backlog (queued + running jobs) is read just before
each kill. After 40 kills, ingest continues only until at least 1000 turns exist, then stops; the
harness waits up to 900 s for the backlog to reach 0 and then reads the outcome with read-only SQL
(a `READ ONLY` transaction) through the API pod.

Definitions (over the turns of the experiment's project):

- lost = turns x 2 scorers - jobs in state `done` or `dead` (covers missing job rows and jobs still
  queued or running). Dead-lettered jobs are not lost (owner's definition) and are reported with
  their `last_error` reasons.
- double-scored = score rows beyond one per (turn_id, scorer, scorer_version). The schema has
  `UNIQUE (turn_id, scorer, scorer_version)` (`migrations/versions/0004_scores.py`), so this is 0 by
  construction; reported anyway, together with (turn_id, scorer) pairs that have more than one row.
- done_unscored = `done` jobs with no score row for their (turn, scorer).

Preconditions (otherwise the run is INCOMPLETE, neither pass nor fail): at least 40 kills made while
the backlog was > 0, and at least 1000 turns ingested.

PASS only if lost = 0, double-scored = 0 and done_unscored = 0. FAIL otherwise, including when the
backlog does not reach 0 within 900 s (those jobs count as lost). Also reported, without a target:
dead-letter count and reasons, the attempts histogram, the kill timeline with backlog, the seconds
of the kill phase and of the drain. NOT RUN if MemAvailable < 3 GiB before the install.

## Run 1 result (reported unchanged) and run 2 (pre-registered here, before it runs)

Run 1, `docs/results/deploy/k8s-chaos-20261125T212753Z.txt` (+ `.json`): NOT RUN as a measurement.
`helm install` failed before anything was ingested or killed: "failed parsing --set-string data: key
"path_efficiency" has no value". The harness passed `config.LEDGER_SCORERS=tool_call_correctness,path_efficiency`
with `--set-string`, which splits on commas. No kill, no ingest, no SQL.

Fix in this commit (harness only, criteria and settings unchanged): the `config` map and
`worker.replicas=3` go to helm as a values file. Checked with `helm template`: API and worker (and
their migrate init containers) get `LEDGER_SCORERS=tool_call_correctness,path_efficiency`,
`LEDGER_VISIBILITY_TIMEOUT_S=10`, `LEDGER_MAX_ATTEMPTS=5`, `LEDGER_RETRY_BACKOFF_S=5`; the worker
Deployment has `replicas: 3`.

Run 2: the same criteria. One run; its file is the verdict for O4.
