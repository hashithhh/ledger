"""Crash safety on Kubernetes (vault L7 analogue): force-kill worker pods while the queue drains.

    python3 scripts/k8s/chaos.py [--context kind-ledger] [--kills 40] [--min-turns 1000] [--seed 1]

Stdlib + kubectl + helm. Installs the Ledger chart into namespace `ledger-chaos` (image built from this
checkout and `kind load`ed, as deploy/terraform/smoke-chart.sh does) with 3 workers, programmatic
scorers only and a short lease, ingests SYNTHETIC traces in waves with the existing harness
(`python -m ledger.bench.load`, run inside the API pod, key passed on stdin), and meanwhile deletes a
random Running worker pod every 5-15 s (`kubectl delete pod --grace-period=0 --force`, this namespace
only). After the last kill it stops ingesting, waits for the queue to drain, and reads the outcome
with read-only SQL through the API pod. The release and namespace are removed at the end.

Counting (pure functions below, unit-tested in tests/test_k8s_chaos.py):
  lost          = expected jobs (turns x scorers) - jobs that reached `done` or `dead`
                  (covers missing job rows and jobs still queued/running)
  done_unscored = `done` jobs with no score row for their (turn, scorer)
  double-scored = score rows beyond one per (turn_id, scorer, scorer_version); the schema has
                  UNIQUE (turn_id, scorer, scorer_version), so this is 0 by construction; also
                  reported: (turn_id, scorer) pairs with more than one score row (any version)
Dead letters are not lost (owner's definition) and are reported with their reasons.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

NS = "ledger-chaos"
PROJECT = "chaos"
SCORERS = ("tool_call_correctness", "path_efficiency")
CONFIG = {  # chart `config` -> LEDGER_* env (src/ledger/config.py)
    "LEDGER_SCORERS": ",".join(SCORERS),
    "LEDGER_VISIBILITY_TIMEOUT_S": "10",  # lease: a killed worker's job is reclaimable after 10 s
    "LEDGER_MAX_ATTEMPTS": "5",  # the default, stated
    "LEDGER_RETRY_BACKOFF_S": "5",  # the default, stated
}
WAVE_TRACES, WAVE_TURNS = 100, 2  # one ingest wave = 200 turns = 400 jobs
BACKLOG_PAUSE = 4000  # skip a wave while this many jobs are queued or running

# Read-only SQL run inside the API pod with its own LEDGER_DATABASE_URL (never printed here).
SQL_PROGRAM = r"""
import json, os, sys
import psycopg
project = sys.argv[1]
IN_PROJECT = "JOIN projects p ON p.id = t.project_id WHERE p.name = %(p)s"
JOBS = f"FROM jobs j JOIN turns t USING (turn_id) {IN_PROJECT}"
SCORES = f"FROM scores s JOIN turns t USING (turn_id) {IN_PROJECT}"
NO_SCORE = "NOT EXISTS (SELECT 1 FROM scores s WHERE s.turn_id = j.turn_id AND s.scorer = j.scorer)"
q = {
    "turns": f"SELECT count(*) FROM turns t {IN_PROJECT}",
    "job_states": f"SELECT j.state, count(*) {JOBS} GROUP BY j.state",
    "attempts": f"SELECT j.attempts, count(*) {JOBS} GROUP BY j.attempts ORDER BY 1",
    "dup_version_groups": (
        f"SELECT count(*) {SCORES} GROUP BY s.turn_id, s.scorer, s.scorer_version HAVING count(*) > 1"
    ),
    "dup_scorer_groups": f"SELECT count(*) {SCORES} GROUP BY s.turn_id, s.scorer HAVING count(*) > 1",
    "score_rows": f"SELECT count(*) {SCORES}",
    "done_unscored": f"SELECT count(*) {JOBS} AND j.state = 'done' AND {NO_SCORE}",
    "dead_reasons": (
        f"SELECT left(coalesce(j.last_error, ''), 160), count(*) {JOBS} AND j.state = 'dead'"
        " GROUP BY 1 ORDER BY 2 DESC"
    ),
    "backlog": "SELECT count(*) FROM jobs WHERE state IN ('queued', 'running')",
}
LEASES = "SELECT count(*) FROM jobs WHERE state = 'running' AND split_part(locked_by, ':', 1) = %(pod)s"
only = sys.argv[2:] or list(q)
out = {}
with psycopg.connect(os.environ["LEDGER_DATABASE_URL"]) as conn:
    conn.read_only = True
    with conn.transaction(), conn.cursor() as cur:
        for name in only:
            if name.startswith("victim_leases="):  # running jobs leased by that pod (worker_id = host:pid)
                cur.execute(LEASES, {"pod": name.split("=", 1)[1]})
                out["victim_leases"] = cur.fetchall()
                continue
            cur.execute(q[name], {"p": project})
            out[name] = cur.fetchall()
print(json.dumps(out, default=str))
"""


# --- counting (pure, unit-tested) -----------------------------------------------------------------
def summarize(sql: dict, scorers: int = len(SCORERS)) -> dict:
    """Turn the SQL result rows into the counts the verdict uses."""
    turns = int(sql["turns"][0][0])
    states = {str(s): int(n) for s, n in sql["job_states"]}
    expected = turns * scorers
    terminal = states.get("done", 0) + states.get("dead", 0)
    return {
        "turns": turns,
        "expected_jobs": expected,
        "job_states": states,
        "jobs_total": sum(states.values()),
        "missing_jobs": max(expected - sum(states.values()), 0),
        "not_terminal": states.get("queued", 0) + states.get("running", 0),
        "lost": max(expected - terminal, 0),
        "dead": states.get("dead", 0),
        "dead_reasons": {str(r): int(n) for r, n in sql["dead_reasons"]},
        "done_unscored": int(sql["done_unscored"][0][0]),
        "double_scored": sum(int(n) - 1 for (n,) in sql["dup_version_groups"]),
        "multi_score_turn_scorer_pairs": len(sql["dup_scorer_groups"]),
        "score_rows": int(sql["score_rows"][0][0]),
        "attempts": {str(a): int(n) for a, n in sql["attempts"]},
    }


def kills_with_backlog(kills: list[dict]) -> int:
    """Kills made while at least one job was queued or running."""
    return sum(1 for k in kills if k.get("backlog") is not None and k["backlog"] > 0)


def kills_with_lease(kills: list[dict]) -> int:
    """Kills whose victim held at least one lease (a running job) just before the kill. No target."""
    return sum(1 for k in kills if (k.get("victim_leases") or 0) > 0)


def verdict(summary: dict, kills: list[dict], min_kills: int = 40, min_turns: int = 1000) -> dict:
    """Pre-registered: PASS iff lost == 0, double_scored == 0, done_unscored == 0, with at least
    `min_kills` kills made during a non-empty backlog and at least `min_turns` turns ingested.
    Below either minimum the run is INCOMPLETE (not a pass, not a fail of the queue)."""
    checks = {
        "lost == 0": summary["lost"] == 0,
        "double_scored == 0": summary["double_scored"] == 0,
        "done_unscored == 0": summary["done_unscored"] == 0,
    }
    enough = {
        f"kills during backlog >= {min_kills}": kills_with_backlog(kills) >= min_kills,
        f"turns >= {min_turns}": summary["turns"] >= min_turns,
    }
    if not all(enough.values()):
        result = "INCOMPLETE"
    else:
        result = "PASS" if all(checks.values()) else "FAIL"
    return {"result": result, "checks": checks, "preconditions": enough}


# --- cluster plumbing -----------------------------------------------------------------------------
def run(cmd: list[str], *, input: str | None = None, check: bool = True, timeout: float = 600) -> str:
    p = subprocess.run(cmd, input=input, capture_output=True, text=True, timeout=timeout)  # noqa: S603
    if check and p.returncode != 0:
        raise RuntimeError(f"{cmd[:4]}... exit {p.returncode}: {p.stderr.strip()[-500:]}")
    return p.stdout


class Cluster:
    def __init__(self, context: str):
        self.ctx = context

    def k(self, *args: str, **kw) -> str:
        return run(["kubectl", "--context", self.ctx, "-n", NS, *args], **kw)

    def sql(self, *names: str) -> dict:
        out = self.k(
            "exec",
            "-i",
            "deploy/ledger-api",
            "-c",
            "api",
            "--",
            "python",
            "-",
            PROJECT,
            *names,
            input=SQL_PROGRAM,
            timeout=60,
        )
        return json.loads(out)

    def backlog(self) -> int | None:
        try:
            return int(self.sql("backlog")["backlog"][0][0])
        except Exception:  # noqa: BLE001 - the API pod may be briefly unavailable; record None
            return None

    def before_kill(self, pod: str) -> tuple[int | None, int | None]:
        """(backlog, victim's leases) in one read-only transaction; (None, None) if the API pod is away."""
        try:
            r = self.sql("backlog", f"victim_leases={pod}")
            return int(r["backlog"][0][0]), int(r["victim_leases"][0][0])
        except Exception:  # noqa: BLE001
            return None, None

    def workers(self) -> list[str]:
        pods = json.loads(self.k("get", "pods", "-l", "app.kubernetes.io/component=worker", "-o", "json"))
        return [
            p["metadata"]["name"]
            for p in pods["items"]
            if p["status"].get("phase") == "Running" and not p["metadata"].get("deletionTimestamp")
        ]


def hardware() -> dict:
    def sh(cmd: str) -> str:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout.strip()  # noqa: S602

    return {
        "lscpu": sh("lscpu | grep -E '^(Model name|CPU\\(s\\)):'"),
        "free_m": sh("free -m"),
        "kernel": platform.release(),
    }


def install(c: Cluster, tag: str) -> None:
    run(["docker", "build", "-q", "-t", f"ledger:{tag}", "."], timeout=1800)
    run(["kind", "load", "docker-image", f"ledger:{tag}", "--name", c.ctx.removeprefix("kind-")], timeout=900)
    run(["kubectl", "--context", c.ctx, "create", "namespace", NS])
    c.k(
        "create",
        "secret",
        "generic",
        "ledger-secrets",
        f"--from-literal=postgres-password={secrets.token_hex(24)}",
    )
    # `config` as a values file: --set-string splits on commas (LEDGER_SCORERS has one).
    values = Path(tempfile.mkstemp(prefix="chaos-values-", suffix=".json")[1])
    values.write_text(json.dumps({"config": CONFIG, "worker": {"replicas": 3}}), encoding="utf-8")
    run(
        [
            "helm",
            "--kube-context",
            c.ctx,
            "install",
            "ledger",
            "deploy/helm/ledger",
            "-n",
            NS,
            "--wait",
            "--timeout",
            "8m",
            "--set",
            "image.repository=ledger",
            "--set-string",
            f"image.tag={tag}",
            "--set",
            "image.pullPolicy=Never",
            "--set",
            "secrets.existingSecret=ledger-secrets",
            "--set",
            "worker.replicas=3",
            "--values",
            str(values),
        ],
        timeout=900,
    )


def teardown(context: str) -> None:
    run(
        ["helm", "--kube-context", context, "uninstall", "ledger", "-n", NS, "--wait"],
        check=False,
        timeout=300,
    )
    run(["kubectl", "--context", context, "delete", "namespace", NS, "--wait=true"], check=False, timeout=600)


def issue_key(c: Cluster) -> str:
    c.k(
        "exec",
        "deploy/ledger-api",
        "-c",
        "api",
        "--",
        "ledger-entrypoint",
        "admin",
        "create-project",
        PROJECT,
        "--reason",
        "O4 chaos run",
    )
    return c.k(
        "exec",
        "deploy/ledger-api",
        "-c",
        "api",
        "--",
        "ledger-entrypoint",
        "admin",
        "issue-key",
        PROJECT,
        "o4",
        "--reason",
        "O4 chaos run",
    ).strip()


def ingest_wave(c: Cluster, key: str) -> dict:
    script = (
        "read -r LEDGER_API_KEY; export LEDGER_API_KEY; exec python -m ledger.bench.load "
        "--api-url http://127.0.0.1:8080 --api-key-env LEDGER_API_KEY "
        f"--total {WAVE_TRACES} --concurrency 4 --turns {WAVE_TURNS} --drain-timeout 0"
    )
    out = c.k(
        "exec",
        "-i",
        "deploy/ledger-api",
        "-c",
        "api",
        "--",
        "sh",
        "-c",
        script,
        input=key + "\n",
        timeout=300,
    )
    return json.loads(out)["ingest"]


def experiment(c: Cluster, kills_target: int, min_turns: int, rng: random.Random, log) -> dict:
    key = issue_key(c)
    c.sql()  # every read-only query once before the first kill: a SQL error aborts here, not after the run
    stop = threading.Event()
    waves: list[dict] = []

    def ingester() -> None:
        while not stop.is_set():
            b = c.backlog()
            if b is not None and b > BACKLOG_PAUSE:
                time.sleep(2)
                continue
            t0 = time.time()
            try:
                w = ingest_wave(c, key)
                w["at"] = t0
                waves.append(w)
                log(f"wave {len(waves)}: created {w['created']}, statuses {w['statuses']}")
            except Exception as exc:  # noqa: BLE001 - recorded, ingest continues
                waves.append({"at": t0, "error": str(exc)[-300:]})
                log(f"wave error: {exc}")
                time.sleep(2)

    th = threading.Thread(target=ingester, daemon=True)
    th.start()
    kills: list[dict] = []
    first_jobs = time.time() + 120
    while (c.backlog() or 0) == 0 and time.time() < first_jobs:  # run 2's first kill came before any job
        time.sleep(2)
    started = time.time()
    while len(kills) < kills_target:
        time.sleep(rng.uniform(5, 15))
        alive = c.workers()
        if not alive:
            log("no Running worker to kill; waiting")
            continue
        victim = rng.choice(alive)
        backlog, leases = c.before_kill(victim)
        c.k("delete", "pod", victim, "--grace-period=0", "--force", "--wait=false", check=False)
        kills.append(
            {
                "at": time.time(),
                "pod": victim,
                "backlog": backlog,
                "victim_leases": leases,
                "alive_before": len(alive),
            }
        )
        log(f"kill {len(kills)}: {victim} (backlog {backlog}, victim leases {leases}, {len(alive)} running)")
    # keep ingesting until the turn minimum is reached, then stop
    while sum(w.get("created", 0) for w in waves) * WAVE_TURNS < min_turns:
        time.sleep(2)
    stop.set()
    th.join(timeout=360)
    kills_done = time.time()

    drain_deadline = time.time() + 900
    while True:
        b = c.backlog()
        if b == 0 or time.time() > drain_deadline:
            break
        time.sleep(5)
    drained = time.time()
    sql = c.sql()
    summary = summarize(sql)
    return {
        "waves": waves,
        "kills": kills,
        "seconds": {
            "kill_phase": round(kills_done - started, 1),
            "drain_after_kills": round(drained - kills_done, 1),
        },
        "drained": b == 0,
        "sql": sql,
        "summary": summary,
        "verdict": verdict(summary, kills),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="scripts/k8s/chaos.py", allow_abbrev=False)
    p.add_argument("--context", default="kind-ledger")
    p.add_argument("--kills", type=int, default=40)
    p.add_argument("--min-turns", type=int, default=1000)
    p.add_argument("--seed", type=int, default=1)
    args = p.parse_args(argv)
    root = Path(run(["git", "rev-parse", "--show-toplevel"]).strip())
    os.chdir(root)
    if run(
        ["pgrep", "-af", "[s]cripts/perf/|[l]edger.perf_host_linux|[n]vidia-smi pmon"], check=False
    ).strip():
        print("an L8 perf session is running; nothing done", file=sys.stderr)
        return 3
    c = Cluster(args.context)
    if run(["kubectl", "--context", c.ctx, "get", "namespace", NS], check=False).strip():
        print(f"namespace {NS} already exists; nothing done", file=sys.stderr)
        return 4
    sha = run(["git", "rev-parse", "HEAD"]).strip()
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    base = Path(f"docs/results/deploy/k8s-chaos-{stamp}")
    lines: list[str] = []

    def log(msg: str) -> None:
        line = f"{time.strftime('%H:%M:%SZ', time.gmtime())} {msg}"
        lines.append(line)
        print(line, flush=True)

    report = {
        "measurement": "Crash safety on Kubernetes (L7 analogue), SYNTHETIC traces",
        "commit": sha,
        "namespace": NS,
        "config": CONFIG,
        "worker_replicas": 3,
        "seed": args.seed,
        "wave": {"traces": WAVE_TRACES, "turns_per_trace": WAVE_TURNS, "backlog_pause": BACKLOG_PAUSE},
        "hardware_before": hardware(),
    }
    try:
        install(c, f"smoke-{sha}")
        log("installed: 1 API, 3 workers, bundled Postgres")
        rng = random.Random(args.seed)  # noqa: S311 - kill timing, not cryptography
        report.update(experiment(c, args.kills, args.min_turns, rng, log))
    except Exception as exc:  # noqa: BLE001 - recorded as the result
        report["error"] = str(exc)[-1000:]
        log(f"ERROR: {exc}")
    finally:
        report["hardware_after"] = hardware()
        report["log"] = lines
        base.with_suffix(".json").write_text(
            json.dumps(report, indent=1, default=str) + "\n", encoding="utf-8"
        )
        write_text_report(base.with_suffix(".txt"), report)
        teardown(c.ctx)
    print(f"done: {base}.json / .txt (release and namespace removed)")
    return 0


def write_text_report(path: Path, r: dict) -> None:
    hw = r["hardware_before"]
    out = [
        f"# O4 crash safety on Kubernetes, commit {r['commit']}",
        hw["lscpu"],
        f"kernel {hw['kernel']}",
        hw["free_m"],
        "",
        f"namespace {r['namespace']}, worker replicas {r['worker_replicas']}, seed {r['seed']}",
        f"config: {r['config']}",
        "",
    ]
    if "error" in r:
        out += [f"ERROR: {r['error']}", ""]
    if "summary" in r:
        s, v = r["summary"], r["verdict"]
        out += [f"verdict: {v['result']}"]
        out += [f"  {k}: {'yes' if ok else 'NO'}" for k, ok in {**v["preconditions"], **v["checks"]}.items()]
        out += [
            "",
            f"kills: {len(r['kills'])} (with backlog > 0: {kills_with_backlog(r['kills'])}; "
            f"victim held a lease: {kills_with_lease(r['kills'])})",
            f"ingest waves: {len(r['waves'])}, turns ingested (DB): {s['turns']}",
            f"seconds: {r['seconds']}, drained: {r['drained']}",
            "",
            "summary:",
        ]
        out += [f"  {k}: {val}" for k, val in s.items()]
    out += ["", "log:", *r.get("log", []), "", "free -m after:", r["hardware_after"]["free_m"]]
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
