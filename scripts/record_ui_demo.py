"""Record real API answers for the read-only web demo (web/demo/recording.json).

    python scripts/record_ui_demo.py --admin-url postgresql://...@127.0.0.1:55432/postgres

Runs the synthetic help desk agent through the real API and worker, reviews some cases, runs the gate on six
versions of the agent, then saves what each GET returns. The conversations are made up and the judge is the
rule-based reference judge, not an AI model; the page says so.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql

from ledger import admin
from ledger.api.app import create_app
from ledger.bench.l5 import _InProcessClient
from ledger.bench.l7 import create_database
from ledger.bench.reference_judge import start_reference_judge
from ledger.cli import execute_run
from ledger.config import Settings
from ledger.db import make_pool
from ledger.examples.seeded_agent import REGRESSIONS, SeededAgent
from ledger.scorers import SCORER_NAMES
from ledger.scoring import build_handler
from ledger.worker import run_once
from ledger.workload import load_workload, run_workload

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "demo" / "recording.json"
# The workload asks every fact in eight phrasings. The demo uses three that always read naturally.
PHRASINGS = ("-3", "-4", "-6")
REASONS = {
    "task_completion": ["Customers ask this every day.", "The old prompt answered this correctly."],
    "tool_call_correctness": ["A search with a wrong argument can return nothing."],
    "groundedness": ["It gave a number that is not in the handbook."],
    "path_efficiency": ["Four searches for one fact makes every answer slower."],
}
RUNS = [
    ("main", []),
    ("PR 12: shorter prompt", ["prompt_change"]),
    ("PR 12: shorter prompt, second try", []),
    ("PR 15: new search tool", ["tool_schema_break"]),
    ("PR 15: new search tool, fixed", []),
    ("PR 18: cheaper model", ["hallucination", "path_loop"]),
]


def record(admin_url: str) -> dict:
    workload = load_workload(ROOT / "workloads" / "synthetic-helpdesk.json")
    questions = [q for q in workload.questions if q["id"].endswith(PHRASINGS)]
    workload = dataclasses.replace(workload, questions=questions)
    expected = {q["question"]: q["expected"] for q in questions}
    judge = start_reference_judge(expected)
    name, db_url = create_database(admin_url)
    try:
        settings = Settings(
            database_url=db_url, scorers=SCORER_NAMES, judge_base_url=judge.url,
            judge_model="reference-judge", judge_temperature="0", cold_start_min_samples=0, dedup="off",
        )  # fmt: skip
        with psycopg.connect(db_url) as conn:
            admin.create_project(conn, "helpdesk", reason="recorded demo", content="30d")
            key = {
                role: admin.issue_key(conn, "helpdesk", label, reason="recorded demo", role=role)
                for role, label in (
                    ("agent", "helpdesk-agent"),
                    ("reviewer", "reviewer"),
                    ("ci", "github-ci"),
                )
            }
        handler = build_handler(settings)
        with make_pool(settings) as pool, TestClient(create_app(settings)) as http:
            pool.wait()
            agent, reviewer, ci = (_InProcessClient(http, key[r]) for r in ("agent", "reviewer", "ci"))

            def drain() -> None:
                while run_once(pool, handler, "worker", settings):
                    pass

            for i, bug in enumerate(REGRESSIONS):
                run_workload(
                    workload, SeededAgent([bug], 0.3), agent, run_label=f"release-{i + 1}",
                    limit=15, offset=i * 15, agent_name="help desk",
                )  # fmt: skip
            drain()
            pending = reviewer.request("GET", "/v1/regressions/pending?limit=500")["items"]
            by_scorer: dict[str, list[dict]] = {}
            for case in pending:
                by_scorer.setdefault(case["scorer"], []).append(case)
            for scorer, cases in by_scorer.items():
                for case, reason in zip(cases, REASONS[scorer], strict=False):
                    one = f"/v1/regressions/{case['id']}"
                    question = reviewer.request("GET", one)["snapshot"]["input"]
                    body = {
                        "expected_behaviour": expected[question],
                        "reason": reason,
                    }
                    reviewer.request("POST", f"{one}/promote", json=body)
            last = by_scorer["task_completion"][-1]
            reviewer.request("POST", f"/v1/regressions/{last['id']}/discard", json={
                "reason": "The same failure is already covered by another test."})  # fmt: skip
            for label, bugs in RUNS:
                execute_run(ci, SeededAgent(bugs), workload.documents, label=label, agent_name="help desk",
                            poll=0.01, between_polls=drain)  # fmt: skip

            gets = ["/v1/stats", "/v1/audit?limit=1000", "/v1/eval-runs?limit=200"]
            gets += [f"/v1/regressions?state={s}&limit=500" for s in ("pending", "promoted", "discarded")]
            answers = {path: reviewer.request("GET", path) for path in gets}
            for path in gets[3:]:
                for case in answers[path]["items"]:
                    one = f"/v1/regressions/{case['id']}"
                    answers[one] = reviewer.request("GET", one)
            for run in answers["/v1/eval-runs?limit=200"]["items"]:
                one = f"/v1/eval-runs/{run['id']}"
                answers[one] = reviewer.request("GET", one)
    finally:
        judge.stop()
        with psycopg.connect(admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
    return {
        "note": "Recorded from the real API. Made-up conversations; a rule-based judge, not an AI model.",
        "answers": answers,
    }


def main() -> None:
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--admin-url", required=True)
    recording = record(p.parse_args().admin_url)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(recording, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"{OUT.relative_to(ROOT)}: {len(recording['answers'])} answers")


if __name__ == "__main__":
    main()
