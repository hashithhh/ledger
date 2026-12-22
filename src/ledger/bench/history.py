"""Does Ledger slow down as finished work piles up?  (docs/results/history-preregistration.md)

    python -m ledger.bench.history --admin-url postgresql://...@127.0.0.1:55433/postgres \\
        [--history 0,100000,1000000] [--jobs 500] [--out f.json]

For each history size, in a fresh database:
1. insert that many finished jobs (two per turn) with their scores, then ANALYZE;
2. time the three queries that run for every job or request: the claim, the ingest backlog check and
   the cold-start check (called through Ledger's own functions, 200 times each);
3. enqueue `jobs` more path-efficiency jobs and time one real worker loop until they are done.

Everything goes through the installed `ledger` package, so running this file against an older checkout
(PYTHONPATH=<checkout>/src) measures the older code. SYNTHETIC rows; no judge.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from pathlib import Path

import psycopg

from ledger.bench.l7 import create_database
from ledger.bench.load import percentile
from ledger.config import Settings
from ledger.db import make_pool
from ledger.queue import backlog, claim, enqueue
from ledger.scorers.base import Score
from ledger.scoring import apply_cold_start, build_handler
from ledger.worker import run_once

SAMPLES = 200
SCORERS = ("tool_call_correctness", "path_efficiency")


def _seed(conn, project_id: int, prefix: str, turns: int) -> None:
    conn.execute(
        "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) "
        "SELECT %s, %s || g, sha256(g::text::bytea), 1 FROM generate_series(1, %s) g",
        (project_id, prefix, turns),
    )
    conn.execute(
        "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored, tool_calls_meta, "
        "expected_min_steps) SELECT encode(sha256((%s || g)::bytea), 'hex'), %s, %s || g, 0, false, "
        """'[{"name": "search", "error": false}]', 1 FROM generate_series(1, %s) g""",
        (prefix, project_id, prefix, turns),
    )


def _history(conn, project_id: int, jobs: int) -> None:
    turns = jobs // len(SCORERS)
    _seed(conn, project_id, "old-", turns)
    for scorer in SCORERS:
        conn.execute(
            "INSERT INTO jobs (turn_id, scorer, state, attempts, max_attempts) "
            "SELECT encode(sha256(('old-' || g)::bytea), 'hex'), %s, 'done', 1, 5 "
            "FROM generate_series(1, %s) g",
            (scorer, turns),
        )
        conn.execute(
            "INSERT INTO scores (turn_id, scorer, scorer_version, value, rationale, low_confidence) "
            "SELECT encode(sha256(('old-' || g)::bytea), 'hex'), %s, 'history', 1, 'SYNTHETIC', false "
            "FROM generate_series(1, %s) g",
            (scorer, turns),
        )


def _timed(fn) -> dict:
    ms = []
    for _ in range(SAMPLES):
        start = time.perf_counter()
        fn()
        ms.append((time.perf_counter() - start) * 1000)
    return {"p50_ms": round(percentile(ms, 50), 3), "p95_ms": round(percentile(ms, 95), 3)}


def measure(admin_url: str, history: int, jobs: int) -> dict:
    name, url = create_database(admin_url)
    settings = Settings(database_url=url, scorers=("path_efficiency",))
    with psycopg.connect(url, autocommit=True) as conn:
        pid = conn.execute("INSERT INTO projects (name) VALUES ('history') RETURNING id").fetchone()[0]
        _history(conn, pid, history)
        _seed(conn, pid, "new-", jobs)
        ids = [r[0] for r in conn.execute("SELECT turn_id FROM turns WHERE trace_id LIKE 'new-%'").fetchall()]
        enqueue(conn, ids, ("path_efficiency",), 5)
        conn.execute("VACUUM ANALYZE")
        ok = Score(1.0, "SYNTHETIC", False, {})

        def claim_and_undo() -> None:
            with conn.transaction(force_rollback=True):
                claim(conn, "bench", settings.visibility_timeout_s)

        row = {
            "finished_jobs": history,
            "claim": _timed(claim_and_undo),
            "backlog_check": _timed(lambda: backlog(conn)),
            "cold_start_check": _timed(lambda: apply_cold_start(conn, pid, "path_efficiency", ok, 30)),
        }
    handler = build_handler(settings)
    with make_pool(settings) as pool:
        pool.wait()
        start = time.perf_counter()
        done = 0
        while run_once(pool, handler, "bench:0", settings):
            done += 1
        seconds = time.perf_counter() - start
    with psycopg.connect(url) as conn:
        scored = conn.execute("SELECT count(*) FROM scores WHERE scorer_version <> 'history'").fetchone()[0]
    row["worker"] = {"jobs": done, "scored": scored, "jobs_per_s": round(done / seconds, 1)}
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
    return row


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ledger.bench.history", allow_abbrev=False)
    p.add_argument("--admin-url", required=True, help="a Postgres URL allowed to CREATE DATABASE")
    p.add_argument("--history", default="0,100000,1000000")
    p.add_argument("--jobs", type=int, default=500)
    p.add_argument("--label", default="")
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)
    rows = []
    for n in args.history.split(","):
        rows.append(measure(args.admin_url, int(n), args.jobs))
        print(json.dumps(rows[-1]), file=sys.stderr, flush=True)
    report = {
        "measurement": "Per-job cost against the number of finished jobs",
        "label": args.label,
        "rows": rows,
        "samples_per_query": SAMPLES,
        "data": "SYNTHETIC rows, metadata only, no judge; one worker loop",
        "host": {"platform": platform.platform(), "python": platform.python_version()},
    }
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
