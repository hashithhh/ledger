"""L7 worker-crash harness: abrupt worker death mid-batch must lose no turn and double-score no turn.

    python -m ledger.bench.l7 --admin-url postgresql://ledger:...@127.0.0.1:55432/postgres \\
        [--trials 100] [--batch 20] [--workers 2] [--seed 1] [--out docs/results/l7-....json]

Per trial: a fresh batch of SYNTHETIC turns is enqueued for the task-completion scorer; `workers` real
worker processes (`python -m ledger.worker`) score it against a FAKE judge (HTTP, 50-150 ms per call);
once one scored turn exists and the victim worker holds a lease, the victim is killed abruptly
(`Popen.kill()`: SIGKILL on POSIX, TerminateProcess on Windows; no handler, no `finally` runs). A
replacement worker starts; the trial ends when no job is queued or running. Then:

  lost          = batch turns without a task_completion score (includes dead-lettered jobs)
  double-scored = task_completion score rows beyond one per turn

Vault L7: target 0 / 0; any non-zero => queue semantics wrong. The harness creates its own database
(ledger_l7_<hex>) on the given server, migrates it, and leaves it in place as evidence.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import subprocess
import sys
import sysconfig
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg import sql

from ledger.bench.fake_judge_server import start_fake_judge
from ledger.identity import turn_id
from ledger.queue import enqueue

ROOT = Path(__file__).resolve().parents[3]
KILL_METHOD = (
    "Popen.kill(): TerminateProcess (Windows)" if os.name == "nt" else "Popen.kill(): SIGKILL (POSIX)"
)
VISIBILITY_TIMEOUT_S = 2.0  # short so a killed worker's lease is reclaimed quickly (production: 300 s)
PENDING_SQL = "SELECT count(*) FROM jobs WHERE turn_id = ANY(%s) AND state IN ('queued', 'running')"


def verdict(lost: int, double: int) -> str:
    return "PASS" if lost == 0 and double == 0 else "FAIL"


def _url_for(admin_url: str, dbname: str) -> str:
    return urlunsplit(urlsplit(admin_url)._replace(path=f"/{dbname}"))


def create_database(admin_url: str) -> tuple[str, str]:
    from alembic import command
    from alembic.config import Config

    name = f"ledger_l7_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    url = _url_for(admin_url, name)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")
    return name, url


def _worker_env(db_url: str, judge_url: str) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        LEDGER_DATABASE_URL=db_url,
        LEDGER_SCORERS="task_completion",
        LEDGER_JUDGE_BASE_URL=judge_url,
        LEDGER_JUDGE_MODEL="fake-judge",
        LEDGER_JUDGE_TEMPERATURE="0",
        LEDGER_JUDGE_TIMEOUT_S="10",
        LEDGER_VISIBILITY_TIMEOUT_S=str(VISIBILITY_TIMEOUT_S),
        LEDGER_POLL_INTERVAL_S="0.05",
        LEDGER_RETRY_BACKOFF_S="0.2",
        LEDGER_COLD_START_MIN_SAMPLES="0",
        LEDGER_POOL_MAX="2",
        LEDGER_LOG_LEVEL="WARNING",
    )
    for key in ("LEDGER_JUDGE_API_KEY_ENV", "LEDGER_JUDGE_EXTRA_BODY", "LEDGER_AGENT_MODEL"):
        env.pop(key, None)
    return env


def worker_argv() -> list[str]:
    """argv that makes the spawned process BE the worker (Popen.pid == the worker's own pid).

    On Windows a venv's python.exe is a launcher that runs the real interpreter as a child, so
    killing Popen.pid would target the launcher, not the worker. Run the base interpreter directly,
    without its own site-packages (-S), and add only this environment's site-packages.
    """
    purelib = sysconfig.get_paths()["purelib"]
    boot = (
        f"import site; site.addsitedir({purelib!r}); import runpy; "
        "runpy.run_module('ledger.worker', run_name='__main__', alter_sys=True)"
    )
    return [getattr(sys, "_base_executable", sys.executable), "-S", "-c", boot]


def _start_worker(env: dict[str, str], log) -> subprocess.Popen:
    return subprocess.Popen(worker_argv(), env=env, stdout=subprocess.DEVNULL, stderr=log)  # noqa: S603


def _seed(conn, project_id: int, trial: int, batch: int) -> list[str]:
    trace = f"l7-trial-{trial}"
    conn.execute(
        "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) VALUES (%s, %s, %s, %s)",
        (project_id, trace, uuid.uuid4().bytes * 2, batch),
    )
    ids = [turn_id("l7", trace, i) for i in range(batch)]
    for i, tid in enumerate(ids):
        conn.execute(
            "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored, input, output) "
            "VALUES (%s, %s, %s, %s, true, %s, %s)",
            (
                tid,
                project_id,
                trace,
                i,
                f"FAKE: synthetic L7 question {i}",
                f"FAKE_SCORE=0.7 synthetic answer {i}",
            ),
        )
    enqueue(conn, ids, ["task_completion"], max_attempts=5)
    return ids


def _victim_holds_lease(conn, pid: int) -> bool:
    return (
        conn.execute(
            "SELECT count(*) FROM jobs WHERE state = 'running' AND split_part(locked_by, ':', 2) = %s",
            (str(pid),),
        ).fetchone()[0]
        > 0
    )


def _count(conn, query: str, params=()) -> int:
    return conn.execute(query, params).fetchone()[0]


def run_trial(conn, env, log, project_id: int, trial: int, batch: int, workers: int, rng) -> dict:
    ids = _seed(conn, project_id, trial, batch)
    started = time.monotonic()
    procs = [_start_worker(env, log) for _ in range(workers)]
    victim = procs[0]
    min_scored = rng.randint(1, max(1, batch // 2))
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        scored = _count(conn, "SELECT count(*) FROM scores WHERE turn_id = ANY(%s)", (ids,))
        if scored >= min_scored and _victim_holds_lease(conn, victim.pid):
            break
        if _count(conn, PENDING_SQL, (ids,)) == 0:
            break
        time.sleep(0.01)
    held_before = _victim_holds_lease(conn, victim.pid)
    victim.kill()
    victim.wait(10)
    mid_job = held_before and _victim_holds_lease(conn, victim.pid)  # lease still held = died mid-job
    procs[0] = _start_worker(env, log)

    deadline = time.monotonic() + 120
    while time.monotonic() < deadline and _count(conn, PENDING_SQL, (ids,)) > 0:
        time.sleep(0.05)
    for p in procs:
        p.kill()
        p.wait(10)

    task_scores = "FROM scores WHERE scorer = 'task_completion' AND turn_id = ANY(%s)"
    scored = _count(conn, f"SELECT count(DISTINCT turn_id) {task_scores}", (ids,))  # noqa: S608 - constant
    rows = _count(conn, f"SELECT count(*) {task_scores}", (ids,))  # noqa: S608 - constant
    return {
        "trial": trial,
        "batch": batch,
        "scored": scored,
        "lost": batch - scored,
        "double_scored": rows - scored,
        "dead_jobs": _count(
            conn, "SELECT count(*) FROM jobs WHERE state = 'dead' AND turn_id = ANY(%s)", (ids,)
        ),
        "unfinished_jobs": _count(conn, PENDING_SQL, (ids,)),
        "reclaimed_jobs": _count(
            conn, "SELECT count(*) FROM jobs WHERE attempts > 1 AND turn_id = ANY(%s)", (ids,)
        ),
        "killed_mid_job": mid_job,
        "killed_after_scores": min_scored,
        "seconds": round(time.monotonic() - started, 2),
    }


def run(
    admin_url: str, trials: int = 100, batch: int = 20, workers: int = 2, seed: int = 1,
    keep_database: bool = True,
) -> dict:  # fmt: skip
    rng = random.Random(seed)  # noqa: S311 - kill timing, not security
    name, db_url = create_database(admin_url)
    judge = start_fake_judge(seed=seed)
    env = _worker_env(db_url, judge.url)
    log_path = Path(os.environ.get("TEMP", "/tmp")) / f"{name}-workers.log"  # noqa: S108 - POSIX fallback
    per_trial = []
    started = time.monotonic()
    try:
        with psycopg.connect(db_url, autocommit=True) as conn, open(log_path, "wb") as log:
            project_id = conn.execute(
                "INSERT INTO projects (name, store_content) VALUES ('l7', true) RETURNING id"
            ).fetchone()[0]
            for trial in range(trials):
                per_trial.append(run_trial(conn, env, log, project_id, trial, batch, workers, rng))
    finally:
        judge.stop()
        if not keep_database:
            with psycopg.connect(admin_url, autocommit=True) as admin:
                admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
    lost = sum(t["lost"] for t in per_trial)
    double = sum(t["double_scored"] for t in per_trial)
    return {
        "measurement": "L7 worker-crash test",
        "trials": trials,
        "batch": batch,
        "workers": workers,
        "seed": seed,
        "database": name,
        "lost_total": lost,
        "double_scored_total": double,
        "verdict": verdict(lost, double),
        "kills": len(per_trial),
        "kills_mid_job": sum(t["killed_mid_job"] for t in per_trial),
        "reclaimed_jobs_total": sum(t["reclaimed_jobs"] for t in per_trial),
        "dead_jobs_total": sum(t["dead_jobs"] for t in per_trial),
        "judge_calls": judge.calls,
        "turns_total": trials * batch,
        "kill_method": KILL_METHOD,
        "judge": "FAKE (HTTP, 50-150 ms per call)",
        "visibility_timeout_s": VISIBILITY_TIMEOUT_S,
        "host": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpus": os.cpu_count(),
        },
        "seconds": round(time.monotonic() - started, 1),
        "worker_log": str(log_path),
        "per_trial": per_trial,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ledger.bench.l7", allow_abbrev=False)
    p.add_argument("--admin-url", required=True, help="a Postgres URL allowed to CREATE DATABASE")
    p.add_argument("--trials", type=int, default=100)
    p.add_argument("--batch", type=int, default=20)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)
    report = run(args.admin_url, args.trials, args.batch, args.workers, args.seed)
    text = json.dumps(report, indent=1)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8", newline="\n")  # LF on every OS
    summary = {k: v for k, v in report.items() if k != "per_trial"}
    print(json.dumps(summary, indent=1))
    return 0 if report["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
