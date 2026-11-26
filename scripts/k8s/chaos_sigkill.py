"""O4b: crash safety on Kubernetes with SIGKILL mid-job (vault L7 analogue). Pre-registered in
docs/results/deploy/preregistration-o4b-k8s-sigkill.md; read it before changing anything here.

    python3 scripts/k8s/chaos_sigkill.py [--context kind-ledger] [--smoke] [--seed 1] [--out-dir DIR]

Stdlib + kubectl + helm + docker (the kind node is a docker container). Installs the Ledger chart in
namespace `ledger-chaos` with 3 workers scoring `task_completion` against a FAKE judge Deployment
(uniform 2-4 s per call, so a job lasts seconds), keeps a backlog with SYNTHETIC ingest waves, and
every 5-10 s SIGKILLs the `worker` container of a pod that holds a lease, from the kind node
(`kill -9 <pid>`: cannot be trapped, so the worker's graceful SIGTERM stop never runs). kubelet
restarts the container. After the last kill it waits for the backlog to drain and reads the outcome
with read-only SQL through the API pod. Release and namespace are removed at the end.

Counting reuses scripts/k8s/chaos.py (summarize); the O4b verdict and kill confirmation are the pure
functions below, unit-tested in tests/test_k8s_chaos_sigkill.py. `--smoke` is a harness check only,
never a verdict (its report's first line says SMOKE).
"""

from __future__ import annotations

import argparse
import json
import os
import random
import runpy
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_o4 = runpy.run_path(str(HERE / "chaos.py"))
summarize, run, hardware, teardown = _o4["summarize"], _o4["run"], _o4["hardware"], _o4["teardown"]

NS = "ledger-chaos"
PROJECT = "chaos"
JUDGE_DELAY_S = (2.0, 4.0)
CONFIG = {  # chart `config` -> LEDGER_* env (src/ledger/config.py); stated in the pre-registration
    "LEDGER_SCORERS": "task_completion",
    "LEDGER_TASK_COMPLETION_MODE": "original",
    "LEDGER_JUDGE_BASE_URL": f"http://fake-judge.{NS}.svc.cluster.local:8000/v1",
    "LEDGER_JUDGE_MODEL": "fake-judge",
    "LEDGER_JUDGE_TEMPERATURE": "0",
    "LEDGER_JUDGE_TIMEOUT_S": "30",
    "LEDGER_COLD_START_MIN_SAMPLES": "0",
    "LEDGER_VISIBILITY_TIMEOUT_S": "10",  # > the 4 s maximum judge delay: a live lease never expires
    "LEDGER_MAX_ATTEMPTS": "5",
    "LEDGER_RETRY_BACKOFF_S": "5",
}
WAVE_TRACES, WAVE_TURNS = 50, 2  # one wave = 100 turns = 100 jobs (one scorer)
BACKLOG_FLOOR = 100  # ingest a wave while fewer jobs than this are queued or running
FULL = {"kills": 40, "min_turns": 600, "min_reclaimed": 20}
SMOKE = {"kills": 3, "min_turns": 60, "min_reclaimed": 1}
KILL_PHASE_CAP_S = 3600
DRAIN_CAP_S = 900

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
    "reclaimed": f"SELECT count(*) {JOBS} AND j.state = 'done' AND j.attempts >= 2",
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
    "leases": (
        "SELECT split_part(locked_by, ':', 1), array_agg(id ORDER BY id) FROM jobs"
        " WHERE state = 'running' GROUP BY 1"
    ),
}
only = sys.argv[2:] or [k for k in q if k != "leases"]
out = {}
with psycopg.connect(os.environ["LEDGER_DATABASE_URL"]) as conn:
    conn.read_only = True
    with conn.transaction(), conn.cursor() as cur:
        for name in only:
            if name.startswith("jobs="):  # final state of the given job ids
                ids = [int(x) for x in name.split("=", 1)[1].split(",") if x]
                cur.execute("SELECT id, state, attempts FROM jobs WHERE id = ANY(%s) ORDER BY id", (ids,))
                out["jobs"] = cur.fetchall()
                continue
            cur.execute(q[name], {"p": project})
            out[name] = cur.fetchall()
print(json.dumps(out, default=str))
"""

JUDGE_MANIFEST = """
apiVersion: apps/v1
kind: Deployment
metadata: {{name: fake-judge, labels: {{app: fake-judge}}}}
spec:
  replicas: 1
  selector: {{matchLabels: {{app: fake-judge}}}}
  template:
    metadata: {{labels: {{app: fake-judge}}}}
    spec:
      containers:
        - name: judge
          image: ledger:{tag}
          imagePullPolicy: Never
          command: ["python", "-m", "ledger.bench.fake_judge_server", "--host", "0.0.0.0",
                    "--port", "8000", "--delay-min", "{lo}", "--delay-max", "{hi}", "--seed", "1"]
          ports: [{{containerPort: 8000}}]
          readinessProbe: {{tcpSocket: {{port: 8000}}, periodSeconds: 2}}
---
apiVersion: v1
kind: Service
metadata: {{name: fake-judge}}
spec:
  selector: {{app: fake-judge}}
  ports: [{{port: 8000, targetPort: 8000}}]
"""


# --- pure, unit-tested --------------------------------------------------------------------------
def confirmed(kill: dict) -> bool:
    """The kill landed: the container restarted and its last termination was SIGKILL (exit 137)."""
    before, after = kill.get("restarts_before"), kill.get("restarts_after")
    return before is not None and after is not None and after > before and kill.get("exit_code") == 137


def counted_kills(kills: list[dict]) -> int:
    """Confirmed kills whose victim held at least one lease just before the kill (precondition 1)."""
    return sum(1 for k in kills if confirmed(k) and len(k.get("victim_jobs") or []) > 0)


def interrupted_outcomes(kills: list[dict], jobs: list[list]) -> dict:
    """How each interrupted job (held by a confirmed victim) ended: counts by (state, attempts>=2)."""
    final = {int(i): (str(s), int(a)) for i, s, a in jobs}
    ids = sorted({j for k in kills if confirmed(k) for j in (k.get("victim_jobs") or [])})
    out: dict[str, int] = {}
    for i in ids:
        state, attempts = final.get(i, ("missing", 0))
        key = f"{state}, attempts {'>= 2' if attempts >= 2 else attempts}"
        out[key] = out.get(key, 0) + 1
    return {"interrupted_jobs": len(ids), "ended": out}


def verdict(summary: dict, kills: list[dict], reclaimed: int, drained: bool, req: dict) -> dict:
    """Pre-registered O4b verdict. INCOMPLETE below any precondition; else PASS iff lost,
    double-scored and done_unscored are all 0 (an undrained backlog counts as lost via summarize)."""
    checks = {
        "lost == 0": summary["lost"] == 0,
        "double_scored == 0": summary["double_scored"] == 0,
        "done_unscored == 0": summary["done_unscored"] == 0,
        "backlog drained": drained,
    }
    enough = {
        f"confirmed kills with a lease >= {req['kills']}": counted_kills(kills) >= req["kills"],
        f"turns >= {req['min_turns']}": summary["turns"] >= req["min_turns"],
        f"re-claimed jobs >= {req['min_reclaimed']}": reclaimed >= req["min_reclaimed"],
    }
    if not all(enough.values()):
        result = "INCOMPLETE"
    else:
        result = "PASS" if all(checks.values()) else "FAIL"
    return {"result": result, "checks": checks, "preconditions": enough}


def pick_victim(leases: dict[str, list[int]], running: list[str], rng: random.Random) -> str | None:
    """A Running worker pod that holds at least one lease, chosen at random; None if there is none."""
    holders = sorted(p for p in running if leases.get(p))
    return rng.choice(holders) if holders else None


# --- cluster plumbing ---------------------------------------------------------------------------
class Cluster:
    def __init__(self, context: str):
        self.ctx = context

    def k(self, *args: str, **kw) -> str:
        return run(["kubectl", "--context", self.ctx, "-n", NS, *args], **kw)

    def sql(self, *names: str) -> dict:
        out = self.k(
            "exec", "-i", "deploy/ledger-api", "-c", "api", "--", "python", "-", PROJECT, *names,
            input=SQL_PROGRAM, timeout=60,
        )  # fmt: skip
        return json.loads(out)

    def backlog(self) -> int | None:
        try:
            return int(self.sql("backlog")["backlog"][0][0])
        except Exception:  # noqa: BLE001 - the API pod may be briefly away; record None
            return None

    def leases(self) -> tuple[int | None, dict[str, list[int]]]:
        """(backlog, {pod: [leased job ids]}) in one read-only transaction."""
        try:
            r = self.sql("backlog", "leases")
            return int(r["backlog"][0][0]), {str(p): [int(i) for i in ids] for p, ids in r["leases"]}
        except Exception:  # noqa: BLE001
            return None, {}

    def worker_pods(self) -> dict[str, dict]:
        pods = json.loads(self.k("get", "pods", "-l", "app.kubernetes.io/component=worker", "-o", "json"))
        out = {}
        for p in pods["items"]:
            cs = next((c for c in p["status"].get("containerStatuses", []) if c["name"] == "worker"), None)
            if not cs:
                continue
            term = (cs.get("lastState") or {}).get("terminated") or {}
            out[p["metadata"]["name"]] = {
                "node": p["spec"].get("nodeName"),
                "running": "running" in (cs.get("state") or {}) and cs.get("ready", False),
                "container_id": (cs.get("containerID") or "").split("://", 1)[-1],
                "restarts": int(cs.get("restartCount", 0)),
                "last_exit_code": term.get("exitCode"),
            }
        return out

    def sigkill(self, node: str, container_id: str) -> int:
        """SIGKILL the container's main process from the kind node; returns the node-side pid."""
        info = json.loads(run(["docker", "exec", node, "crictl", "inspect", container_id], timeout=60))
        pid = int(info["info"]["pid"])
        if pid <= 1:
            raise RuntimeError(f"implausible container pid {pid}")
        run(["docker", "exec", node, "kill", "-9", str(pid)], timeout=30)
        return pid


def install(c: Cluster, tag: str) -> None:
    run(["docker", "build", "-q", "-t", f"ledger:{tag}", "."], timeout=1800)
    run(["kind", "load", "docker-image", f"ledger:{tag}", "--name", c.ctx.removeprefix("kind-")], timeout=900)
    run(["kubectl", "--context", c.ctx, "create", "namespace", NS])
    manifest = JUDGE_MANIFEST.format(tag=tag, lo=JUDGE_DELAY_S[0], hi=JUDGE_DELAY_S[1])
    c.k("apply", "-f", "-", input=manifest)
    c.k("rollout", "status", "deploy/fake-judge", "--timeout=180s", timeout=240)
    c.k(
        "create",
        "secret",
        "generic",
        "ledger-secrets",
        f"--from-literal=postgres-password={secrets.token_hex(24)}",
    )
    values = Path(tempfile.mkstemp(prefix="o4b-values-", suffix=".json")[1])
    values.write_text(json.dumps({"config": CONFIG, "worker": {"replicas": 3}}), encoding="utf-8")
    run(
        [
            "helm", "--kube-context", c.ctx, "install", "ledger", "deploy/helm/ledger", "-n", NS,
            "--wait", "--timeout", "8m", "--set", "image.repository=ledger", "--set-string",
            f"image.tag={tag}", "--set", "image.pullPolicy=Never", "--set",
            "secrets.existingSecret=ledger-secrets", "--values", str(values),
        ],
        timeout=900,
    )  # fmt: skip


def issue_key(c: Cluster) -> str:
    base = ["exec", "deploy/ledger-api", "-c", "api", "--", "ledger-entrypoint", "admin"]
    # task_completion needs turn content: a metadata-only project (the default, ADR-013) gets no jobs.
    c.k(*base, "create-project", PROJECT, "--store-content", "--reason", "O4b chaos run")
    return c.k(*base, "issue-key", PROJECT, "o4b", "--reason", "O4b chaos run").strip()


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


def wait_restart(c: Cluster, pod: str, before: int, timeout_s: float = 120) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        info = c.worker_pods().get(pod)
        if info and info["restarts"] > before:
            return info
        time.sleep(1)
    return c.worker_pods().get(pod) or {}


def experiment(c: Cluster, req: dict, rng: random.Random, log) -> dict:
    key = issue_key(c)
    c.sql()  # every read-only query once before the first kill: a SQL error aborts here
    stop = threading.Event()
    waves: list[dict] = []

    def ingester() -> None:
        while not stop.is_set():
            b = c.backlog()
            if b is None or b >= BACKLOG_FLOOR:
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
    deadline = time.time() + 120  # fail fast if ingest enqueues nothing (smoke 1: no jobs, 35 min spent)
    while (c.backlog() or 0) == 0:
        if time.time() > deadline:
            stop.set()
            raise RuntimeError("no job enqueued within 120 s of ingest; check LEDGER_SCORERS / store_content")
        time.sleep(2)
    kills: list[dict] = []
    started = time.time()
    while counted_kills(kills) < req["kills"] and time.time() - started < KILL_PHASE_CAP_S:
        time.sleep(rng.uniform(5, 10))
        pods = c.worker_pods()
        backlog, leases = c.leases()
        victim = pick_victim(leases, [p for p, i in pods.items() if i["running"]], rng)
        if victim is None:
            log(f"no Running worker holds a lease (backlog {backlog}); no kill")
            continue
        info = pods[victim]
        k = {"at": time.time(), "pod": victim, "backlog": backlog, "victim_jobs": leases.get(victim, []),
             "restarts_before": info["restarts"]}  # fmt: skip
        try:
            k["node_pid"] = c.sigkill(info["node"], info["container_id"])
        except Exception as exc:  # noqa: BLE001 - recorded; the kill does not count
            k["error"] = str(exc)[-300:]
        after = wait_restart(c, victim, info["restarts"])
        k["restarts_after"], k["exit_code"] = after.get("restarts"), after.get("last_exit_code")
        k["confirmed"] = confirmed(k)
        kills.append(k)
        log(
            f"kill {len(kills)}: {victim} jobs {k['victim_jobs']} backlog {backlog} "
            f"restarts {k['restarts_before']}->{k['restarts_after']} exit {k['exit_code']} "
            f"(counted {counted_kills(kills)}/{req['kills']})"
        )
    stop.set()
    th.join(timeout=360)
    kills_done = time.time()
    b = None
    while time.time() - kills_done < DRAIN_CAP_S:
        b = c.backlog()
        if b == 0:
            break
        time.sleep(5)
    drained_at = time.time()
    sql = c.sql()
    ids = sorted({j for k in kills if confirmed(k) for j in k["victim_jobs"]})
    jobs = c.sql("jobs=" + ",".join(map(str, ids)))["jobs"] if ids else []
    summary = summarize(sql, scorers=1)
    reclaimed = int(sql["reclaimed"][0][0])
    return {
        "waves": waves,
        "kills": kills,
        "seconds": {"kill_phase": round(kills_done - started, 1), "drain": round(drained_at - kills_done, 1)},
        "drained": b == 0,
        "sql": sql,
        "summary": summary,
        "reclaimed": reclaimed,
        "interrupted": interrupted_outcomes(kills, jobs),
        "verdict": verdict(summary, kills, reclaimed, b == 0, req),
    }


def write_text_report(path: Path, r: dict) -> None:
    hw = r["hardware_before"]
    head = "SMOKE (harness check, NOT a verdict)" if r["smoke"] else "O4b verdict run"
    out = [f"# {head}: crash safety on Kubernetes with SIGKILL mid-job, commit {r['commit']}"]
    out += [hw["lscpu"], f"kernel {hw['kernel']}", hw["free_m"], ""]
    out += [
        f"requirements: {r['requirements']}",
        f"config: {r['config']}",
        f"judge delay s: {JUDGE_DELAY_S}",
        "",
    ]
    if "error" in r:
        out += [f"ERROR: {r['error']}", ""]
    if "summary" in r:
        v = r["verdict"]
        out += [f"verdict: {v['result']}"]
        out += [f"  {k}: {'yes' if ok else 'NO'}" for k, ok in {**v["preconditions"], **v["checks"]}.items()]
        out += [
            "",
            f"kills: {len(r['kills'])} attempted, {sum(1 for k in r['kills'] if confirmed(k))} confirmed, "
            f"{counted_kills(r['kills'])} counted (confirmed, victim held a lease)",
            f"re-claimed jobs (done, attempts >= 2): {r['reclaimed']}",
            f"interrupted jobs: {r['interrupted']}",
            f"waves: {len(r['waves'])}; seconds: {r['seconds']}; drained: {r['drained']}",
            "",
            "summary:",
        ]
        out += [f"  {k}: {val}" for k, val in r["summary"].items()]
    out += ["", "log:", *r.get("log", []), "", "free -m after:", r["hardware_after"]["free_m"]]
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="scripts/k8s/chaos_sigkill.py", allow_abbrev=False)
    p.add_argument("--context", default="kind-ledger")
    p.add_argument(
        "--smoke", action="store_true", help="harness check with reduced requirements; not a verdict"
    )
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--out-dir", default="docs/results/deploy")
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
    req = SMOKE if args.smoke else FULL
    sha = run(["git", "rev-parse", "HEAD"]).strip()
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    base = Path(args.out_dir) / f"k8s-sigkill-{'smoke-' if args.smoke else ''}{stamp}"
    base.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []

    def log(msg: str) -> None:
        line = f"{time.strftime('%H:%M:%SZ', time.gmtime())} {msg}"
        lines.append(line)
        print(line, flush=True)

    report = {
        "measurement": "O4b crash safety on Kubernetes, SIGKILL mid-job, FAKE judge, SYNTHETIC traces",
        "smoke": args.smoke,
        "commit": sha,
        "requirements": req,
        "config": CONFIG,
        "judge_delay_s": JUDGE_DELAY_S,
        "worker_replicas": 3,
        "seed": args.seed,
        "wave": {"traces": WAVE_TRACES, "turns_per_trace": WAVE_TURNS, "backlog_floor": BACKLOG_FLOOR},
        "hardware_before": hardware(),
    }
    rc = 0
    try:
        install(c, f"o4b-{sha[:12]}")
        log("installed: 1 API, 3 workers, bundled Postgres, FAKE judge")
        rng = random.Random(args.seed)  # noqa: S311 - kill timing, not cryptography
        report.update(experiment(c, req, rng, log))
        log(f"verdict: {report['verdict']['result']}")
    except Exception as exc:  # noqa: BLE001 - recorded as the result
        report["error"] = str(exc)[-1000:]
        log(f"ERROR: {exc}")
        rc = 1
    finally:
        report["hardware_after"] = hardware()
        report["log"] = lines
        base.with_suffix(".json").write_text(
            json.dumps(report, indent=1, default=str) + "\n", encoding="utf-8"
        )
        write_text_report(base.with_suffix(".txt"), report)
        teardown(c.ctx)
    print(f"done: {base}.json / .txt (release and namespace removed)")
    return rc


if __name__ == "__main__":
    sys.exit(main())
