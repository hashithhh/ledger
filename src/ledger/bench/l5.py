"""L5 / L5b measurement: does the gate catch injected regressions, and leave an unchanged agent alone?

    python -m ledger.bench.l5 --admin-url postgresql://...@127.0.0.1:55432/postgres \\
        [--rate 0.25] [--k K] [--l5b-runs 20] [--content scored] [--out docs/results/l5-....json]

1. Production phase (SYNTHETIC): the seeded agent runs the helpdesk workload once per regression kind
   (deterministic `rate` subset) through the real pipeline; every proposed case is promoted with its
   draft as the expected behaviour by a SIMULATED reviewer (no human in this run).
2. Baseline: one gate run of the unchanged agent against the promoted suite.
3. L5: one gate run per regression kind, that kind injected on every call (rate 1.0). Caught = the run
   is `regressed` (exit 1). Vault target 5/5; < 5/5 => the gate is decorative.
4. L5b: `l5b_runs` gate runs of the unchanged agent. False block = the run is not `passed`.
   Vault target <= 5%; kill > 20% (G3).
With `--content scored` (L5d, docs/results/l5d-preregistration.md) the project erases content as soon as the
policy allows it, after every batch of scoring, and the report counts what is left at the end.
The gate logic is ledger.cli.execute_run (what `ledger run` and the GitHub Action use), in process.
LLM scorers are graded by the DETERMINISTIC reference judge; the seeded agent is deterministic too, so
L5b here cannot exercise non-determinism (the flake policy, ADR-018) at all.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from pathlib import Path

import psycopg
from psycopg import sql

from ledger.bench.l7 import create_database
from ledger.bench.reference_judge import start_reference_judge
from ledger.cli import EXIT_FOR_STATE, EXIT_INFRA, execute_run
from ledger.examples.seeded_agent import REGRESSIONS, SeededAgent
from ledger.workload import load_workload, run_workload

ROOT = Path(__file__).resolve().parents[3]
WORKLOAD = ROOT / "workloads" / "synthetic-helpdesk.json"
REVIEWER = "simulated reviewer: every proposed case promoted with its draft as the expected behaviour"


def l5_verdict(caught: int, kinds: int) -> str:
    return "PASS" if caught == kinds else "FAIL (kill threshold < 5/5)"


def l5b_verdict(false_blocks: int, runs: int) -> str:
    rate = false_blocks / runs
    if rate <= 0.05:
        return "PASS"
    if rate > 0.20:
        return "FAIL (kill threshold > 20% fires: G3)"
    return "FAIL (above target)"


class _InProcessClient:
    """`request` for the gate and `ingest` for the workload runner, over a FastAPI TestClient."""

    def __init__(self, test_client, key: str):
        self.tc, self.headers = test_client, {"Authorization": f"Bearer {key}"}

    def request(self, method: str, path: str, json=None, params=None):
        r = self.tc.request(method, path, json=json, params=params, headers=self.headers)
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {path}: HTTP {r.status_code} {r.text[:300]}")
        return r.json()

    def ingest(self, payload: dict):
        r = self.tc.post("/v1/traces", json=payload, headers=self.headers)
        if r.status_code != 201:
            raise RuntimeError(f"ingest failed: HTTP {r.status_code} {r.text[:200]}")
        return r.json(), r.headers.get("Idempotent-Replay") == "true"


def _gate(client, agent, documents, k, label, drain) -> dict:
    got = execute_run(client, agent, documents, k=k, label=label, agent_name="seeded-agent", timeout=600,
                      poll=0.01, between_polls=drain)  # fmt: skip
    failing_scorers = sorted({c["scorer"] for c in got["cases"] if c["verdict"] == "fail"})
    return {
        "run_id": got["id"],
        "state": got["state"],
        "exit_code": EXIT_FOR_STATE.get(got["state"], EXIT_INFRA),
        "cases": len(got["cases"]),
        "summary": got["summary"],
        "failing_scorers": failing_scorers,
        "k": got["k"],
        "min_passes": got["min_passes"],
    }


def _content_left(db_url: str, workload) -> dict:
    """What an operator reading the whole database would still find of the conversations."""
    answers = [q["expected"] for q in workload.questions]
    with psycopg.connect(db_url) as conn:
        tables = [r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
        rows = {}
        for table in tables:
            query = sql.SQL("SELECT count(*) FROM {} t WHERE to_jsonb(t)::text LIKE ANY(%s)")
            patterns = ["%" + json.dumps(a)[1:-1].replace("\\", "\\\\") + "%" for a in answers]
            if n := conn.execute(query.format(sql.Identifier(table)), (patterns,)).fetchone()[0]:
                rows[table] = n
        turns, stored = conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE content_stored) FROM turns"
        ).fetchone()
    return {"turns": turns, "turns_with_content": stored, "rows_quoting_an_expected_answer": rows}


def run(admin_url: str, rate: float = 0.25, k: int | None = None, l5b_runs: int = 20,
        keep_database: bool = True, content: str = "forever") -> dict:  # fmt: skip
    from fastapi.testclient import TestClient

    from ledger.api.app import create_app
    from ledger.auth import create_api_key
    from ledger.config import Settings
    from ledger.db import make_pool
    from ledger.retention import parse_policy, sweep
    from ledger.scorers import SCORER_NAMES
    from ledger.scoring import build_handler
    from ledger.worker import run_once

    started = time.monotonic()
    workload = load_workload(WORKLOAD)
    judge = start_reference_judge({q["question"]: q["expected"] for q in workload.questions})
    name, db_url = create_database(admin_url)
    try:
        settings = Settings(
            database_url=db_url, scorers=SCORER_NAMES, judge_base_url=judge.url,
            judge_model="reference-judge", judge_temperature="0", cold_start_min_samples=0, dedup="off",
            max_pending_jobs=1_000_000,
        )  # fmt: skip
        with psycopg.connect(db_url, autocommit=True) as conn:
            pid = conn.execute(
                "INSERT INTO projects (name, store_content, content_ttl_s) VALUES ('l5', %s, %s) "
                "RETURNING id",
                parse_policy(content),
            ).fetchone()[0]
            key = create_api_key(conn, pid, "l5-harness")
        handler = build_handler(settings)
        with make_pool(settings) as pool, TestClient(create_app(settings)) as tc:
            pool.wait()

            erased = 0

            def drain() -> None:
                nonlocal erased
                while run_once(pool, handler, "l5-worker", settings):
                    pass
                with pool.connection() as conn:
                    while n := sweep(conn):
                        erased += n

            client = _InProcessClient(tc, key)
            for kind in REGRESSIONS:
                run_workload(workload, SeededAgent([kind], rate), client, run_label=f"prod-{kind}",
                             agent_name="seeded-agent")  # fmt: skip
            drain()
            after_id = 0
            while True:
                page = client.request(
                    "GET", "/v1/regressions/pending", params={"after_id": after_id, "limit": 500}
                )
                for c in page["items"]:
                    client.request("POST", f"/v1/regressions/{c['id']}/promote", json={
                        "expected_behaviour": c["expected_behaviour_draft"],
                        "reason": "L5 harness: " + REVIEWER})  # fmt: skip
                if page["next_after_id"] is None:
                    break
                after_id = page["next_after_id"]
            with psycopg.connect(db_url) as conn:
                by_root = conn.execute(
                    "SELECT snapshot->'metadata'->'agent'->'seeded'->>0, scorer, count(*) FROM cases "
                    "WHERE state = 'promoted' GROUP BY 1, 2 ORDER BY 1, 2"
                ).fetchall()
            documents = workload.documents
            baseline = _gate(client, SeededAgent([]), documents, k, "l5-baseline-unchanged", drain)
            l5_runs = []
            for kind in REGRESSIONS:
                result = _gate(client, SeededAgent([kind], 1.0), documents, k, f"l5-{kind}", drain)
                l5_runs.append({"kind": kind, **result})
            l5b = [_gate(client, SeededAgent([]), documents, k, f"l5b-{i}", drain) for i in range(l5b_runs)]
            drain()  # the last run is only finished once its result has been read
            left = _content_left(db_url, workload)
    finally:
        judge.stop()
        if not keep_database:
            with psycopg.connect(admin_url, autocommit=True) as admin:
                admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))

    cases_by_root: dict[str, dict[str, int]] = {}
    for root, scorer, count in by_root:
        cases_by_root.setdefault(root or "none", {})[scorer] = count
    caught = sum(r["state"] == "regressed" for r in l5_runs)
    false_blocks = sum(r["state"] != "passed" for r in l5b)
    return {
        "measurement": "L5 injected regressions caught / L5b false-block rate",
        "judge": "DETERMINISTIC reference judge (oracle on the synthetic answers) for task_completion and "
        "groundedness; programmatic scorers are the real ones",
        "agent": "seeded-failure example agent (deterministic, no LLM), SYNTHETIC helpdesk workload",
        "suite": {
            "reviewer": REVIEWER,
            "production_rate": rate,
            "promoted_cases": sum(n for scorers in cases_by_root.values() for n in scorers.values()),
            "cases_by_root": cases_by_root,
        },
        "baseline_unchanged": baseline,
        "l5": {
            "runs": l5_runs,
            "caught": caught,
            "kinds": len(REGRESSIONS),
            "verdict": l5_verdict(caught, len(REGRESSIONS)),
        },  # fmt: skip
        "l5b": {
            "runs": l5b,
            "false_blocks": false_blocks,
            "rate": false_blocks / len(l5b) if l5b else None,
            "verdict": l5b_verdict(false_blocks, len(l5b)) if l5b else None,
        },  # fmt: skip
        "content": {"policy": content, "turns_erased": erased, **left},
        "database": name if keep_database else None,
        "host": {"platform": platform.platform(), "python": platform.python_version()},
        "seconds": round(time.monotonic() - started, 1),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ledger.bench.l5", allow_abbrev=False)
    p.add_argument("--admin-url", required=True, help="a Postgres URL allowed to CREATE DATABASE")
    p.add_argument("--rate", type=float, default=0.25)
    p.add_argument("--k", type=int, default=None, help="attempts per case (default: the flake policy)")
    p.add_argument("--l5b-runs", type=int, default=20)
    p.add_argument("--content", default="forever", help="the project's content policy (ADR-025)")
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)
    report = run(args.admin_url, args.rate, args.k, args.l5b_runs, content=args.content)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    summary = {k: v for k, v in report.items() if k not in ("l5", "l5b")}
    summary["l5"] = {k: v for k, v in report["l5"].items() if k != "runs"}
    summary["l5b"] = {k: v for k, v in report["l5b"].items() if k != "runs"}
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
