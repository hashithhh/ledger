"""L5c / L5c-b: the gate on a METADATA-ONLY project (pre-registered in docs/results/l5c-preregistration.md).

    python -m ledger.bench.l5c --admin-url postgresql://...@127.0.0.1:55432/postgres \
        [--l5b-runs 20] [--out f.json]

The L5 procedure (ledger.bench.l5) with three differences: the project has content storage OFF (ADR-013,
the default install); only the programmatic scorers run (no judge); and the SIMULATED reviewer supplies each
case's replay input at promotion (ADR-013b option B), taken from the workload by the case's trace id, standing
in for a reviewer copying the question from their own records. The server cannot verify that input.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from pathlib import Path

import psycopg

from ledger.bench.l5 import WORKLOAD, _gate, _InProcessClient, l5_verdict, l5b_verdict
from ledger.bench.l7 import create_database
from ledger.examples.seeded_agent import REGRESSIONS, SeededAgent
from ledger.workload import load_workload, run_workload

SCORERS = ("tool_call_correctness", "path_efficiency")
REVIEWER = (
    "simulated reviewer: every proposed case promoted with its draft as the expected behaviour and the "
    "original question (looked up from the workload by trace id) as the replay input"
)


def run(admin_url: str, rate: float = 0.25, k: int | None = None, l5b_runs: int = 20) -> dict:
    from fastapi.testclient import TestClient

    from ledger.api.app import create_app
    from ledger.auth import create_api_key
    from ledger.config import Settings
    from ledger.db import make_pool
    from ledger.scoring import build_handler
    from ledger.worker import run_once

    started = time.monotonic()
    workload = load_workload(WORKLOAD)
    # The reviewer's own records: trace id -> question (trace ids are wl-<workload>-<label>-<question id>).
    question_for = {f"wl-{workload.name}-prod-{kind}-{q['id']}": q["question"]
                    for kind in REGRESSIONS for q in workload.questions}  # fmt: skip
    name, db_url = create_database(admin_url)
    settings = Settings(database_url=db_url, scorers=SCORERS, cold_start_min_samples=0, dedup="off",
                        max_pending_jobs=1_000_000)  # fmt: skip
    with psycopg.connect(db_url, autocommit=True) as conn:
        pid = conn.execute(
            "INSERT INTO projects (name, store_content) VALUES ('l5c', false) RETURNING id"
        ).fetchone()[0]
        key = create_api_key(conn, pid, "l5c-harness")
    handler = build_handler(settings)
    with make_pool(settings) as pool, TestClient(create_app(settings)) as tc:
        pool.wait()

        def drain() -> None:
            while run_once(pool, handler, "l5c-worker", settings):
                pass

        client = _InProcessClient(tc, key)
        for kind in REGRESSIONS:
            run_workload(workload, SeededAgent([kind], rate), client, run_label=f"prod-{kind}",
                         agent_name="seeded-agent")  # fmt: skip
        drain()
        promoted = 0
        after_id = 0
        while True:
            page = client.request(
                "GET", "/v1/regressions/pending", params={"after_id": after_id, "limit": 500}
            )
            for c in page["items"]:
                client.request("POST", f"/v1/regressions/{c['id']}/promote", json={
                    "expected_behaviour": c["expected_behaviour_draft"],
                    "reason": "L5c harness: " + REVIEWER,
                    "input": question_for[c["trace_id"]]})  # fmt: skip
                promoted += 1
            if page["next_after_id"] is None:
                break
            after_id = page["next_after_id"]
        with psycopg.connect(db_url) as conn:
            by_root = conn.execute(
                "SELECT snapshot->'metadata'->'agent'->'seeded'->>0, scorer, count(*) FROM cases "
                "WHERE state = 'promoted' GROUP BY 1, 2 ORDER BY 1, 2"
            ).fetchall()
            stored_content = conn.execute("SELECT count(*) FROM turns WHERE content_stored").fetchone()[0]
        documents = workload.documents
        baseline = _gate(client, SeededAgent([]), documents, k, "l5c-baseline-unchanged", drain)
        l5_runs = []
        for kind in REGRESSIONS:
            result = _gate(client, SeededAgent([kind], 1.0), documents, k, f"l5c-{kind}", drain)
            l5_runs.append({"kind": kind, **result})
        l5b = [_gate(client, SeededAgent([]), documents, k, f"l5c-b-{i}", drain) for i in range(l5b_runs)]

    cases_by_root: dict[str, dict[str, int]] = {}
    for root, scorer, count in by_root:
        cases_by_root.setdefault(root or "none", {})[scorer] = count
    caught = sum(r["state"] == "regressed" for r in l5_runs)
    false_blocks = sum(r["state"] != "passed" for r in l5b)
    return {
        "measurement": "L5c injected regressions caught / L5c-b false-block rate, METADATA-ONLY project",
        "project": "store_content = false (ADR-013 default); scorers: " + ", ".join(SCORERS) + "; no judge",
        "agent": "seeded-failure example agent (deterministic, no LLM), SYNTHETIC helpdesk workload",
        "suite": {
            "reviewer": REVIEWER,
            "production_rate": rate,
            "promoted_cases": promoted,
            "cases_by_root": cases_by_root,
        },  # fmt: skip
        "turns_with_content_stored": stored_content,
        "baseline_unchanged": baseline,
        "l5c": {
            "runs": l5_runs,
            "caught": caught,
            "kinds": len(REGRESSIONS),
            "verdict": l5_verdict(caught, len(REGRESSIONS)),
        },  # fmt: skip
        "l5c_b": {
            "runs": l5b,
            "false_blocks": false_blocks,
            "rate": false_blocks / len(l5b) if l5b else None,
            "verdict": l5b_verdict(false_blocks, len(l5b)) if l5b else None,
        },  # fmt: skip
        "database": name,
        "host": {"platform": platform.platform(), "python": platform.python_version()},
        "seconds": round(time.monotonic() - started, 1),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ledger.bench.l5c", allow_abbrev=False)
    p.add_argument("--admin-url", required=True, help="a Postgres URL allowed to CREATE DATABASE")
    p.add_argument("--rate", type=float, default=0.25)
    p.add_argument("--k", type=int, default=None)
    p.add_argument("--l5b-runs", type=int, default=20)
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)
    report = run(args.admin_url, args.rate, args.k, args.l5b_runs)
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    summary = {k: v for k, v in report.items() if k not in ("l5c", "l5c_b")}
    summary["l5c"] = {k: v for k, v in report["l5c"].items() if k != "runs"}
    summary["l5c_b"] = {k: v for k, v in report["l5c_b"].items() if k != "runs"}
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
