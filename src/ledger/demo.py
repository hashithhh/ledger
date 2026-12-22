"""See the whole loop once, on made-up conversations: `docker compose run --rm api demo`.

A small rule-based help desk agent answers questions. A bug is switched on for some of them. Ledger scores
every answer and sets the bad ones aside, you approve them, and the gate then passes the fixed agent and
stops the one with the bug. Nothing here is mocked: it talks to the running API and worker over HTTP. No AI
model is needed, because the two scorers in use are plain code.

    ledger-entrypoint demo [--auto] [--api-url http://api:8080] [--open-url http://127.0.0.1:8080]

`--auto` approves every case instead of waiting for you. Exit code: 0 if the gate behaved as described.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import psycopg

from ledger import admin
from ledger.cli import EXIT_FOR_STATE, EXIT_INFRA, execute_run
from ledger.client import LedgerClient, LedgerError
from ledger.examples.seeded_agent import SeededAgent
from ledger.workload import load_workload, run_workload

WORKLOAD = "workloads/synthetic-helpdesk.json"
QUESTIONS = 40
# Each bug hits about one question in eight, always the same ones.
BUGS = {
    "path_loop": "called its search tool four times",
    "tool_schema_break": "sent the tool wrong arguments",
}
RATE = 0.12


def _workload():
    for base in (Path.cwd(), Path(__file__).resolve().parents[2]):
        if (base / WORKLOAD).exists():
            return load_workload(base / WORKLOAD)
    raise SystemExit(f"{WORKLOAD} not found")


def _wait_until_scored(reviewer: LedgerClient, timeout_s: float) -> dict:
    deadline = time.monotonic() + timeout_s
    while True:
        stats = reviewer.request("GET", "/v1/stats")
        if not stats["jobs"]["queued"] and not stats["jobs"]["running"]:
            return stats
        if time.monotonic() > deadline:
            raise SystemExit("the worker has not finished scoring; is it running? (docker compose ps)")
        time.sleep(0.5)


def _gate(ci: LedgerClient, agent, documents: dict, label: str) -> tuple[int, dict]:
    run = execute_run(ci, agent, documents, label=label, agent_name="demo help desk", timeout=120, poll=0.5)
    return EXIT_FOR_STATE.get(run["state"], EXIT_INFRA), run


def run(database_url: str, api_url: str, open_url: str, auto: bool, say=print, ask=input) -> int:
    workload = _workload()
    name = f"demo-{int(time.time())}"
    with psycopg.connect(database_url) as conn:
        admin.create_project(conn, name, reason="demo", content="30d")
        keys = {
            role: admin.issue_key(conn, name, role, reason="demo", role=role)
            for role in ("agent", "reviewer", "ci")
        }
    say("Ledger demo. The agent is a small rule-based help desk, and every conversation is made up.\n")
    with (
        LedgerClient(api_url, keys["agent"]) as agent,
        LedgerClient(api_url, keys["reviewer"]) as reviewer,
        LedgerClient(api_url, keys["ci"]) as ci,
    ):
        for bug in BUGS:
            report = run_workload(workload, SeededAgent([bug], RATE), agent, run_label=bug, limit=QUESTIONS,
                                  agent_name="demo help desk")  # fmt: skip
            if report["failed"]:
                raise SystemExit(f"{report['failed']} conversations could not be sent")
        stats = _wait_until_scored(reviewer, 120)
        found = stats["cases"]["pending"]
        say(f"1. The agent answered {QUESTIONS * len(BUGS)} questions. In some of them it")
        say(f"   {', or '.join(BUGS.values())}.")
        say(f"   Ledger scored every answer and set {found} aside for review.\n")
        if auto:
            page = reviewer.request("GET", "/v1/regressions/pending", params={"limit": 500})
            for case in page["items"]:
                body = {"expected_behaviour": "Answer with one valid search.", "reason": "demo --auto"}
                reviewer.request("POST", f"/v1/regressions/{case['id']}/promote", json=body)
            say(f"2. Approved all {len(page['items'])} as tests (--auto).\n")
        else:
            say(f"2. Review them at  {open_url}/ui/")
            say(f"   with this key:  {keys['reviewer']}")
            say("   Approve as many as you like.")
            ask("   Then press Enter here. ")
            say("")
        fixed_code, fixed = _gate(ci, SeededAgent([]), workload.documents, "fixed agent")
        if not fixed["cases"]:
            say("No case was approved, so there is nothing to test. Run the demo again to try it.")
            return 1
        broken_code, broken = _gate(ci, SeededAgent(list(BUGS)), workload.documents, "bugs back in")
    total = len(fixed["cases"])
    say(f"3. Gate on the fixed agent:        {fixed['state']}, {fixed['summary']['passed']} of {total} tests")
    say(f"   pass. Exit code {fixed_code}.")
    failed = [c for c in broken["cases"] if c["verdict"] == "fail"]
    say(f"4. Gate with the bugs back in:     {broken['state']}, {len(failed)} of {total} tests fail.")
    say(f"   Exit code {broken_code}, which stops the merge.")
    for case in failed[:3]:
        values = [a["value"] for a in case["attempts"] if a["value"] is not None]
        got = f"{min(values):.2f}" if values else "no score"
        say(f"     #{case['case_id']} {case['scorer']}: {got}, needs {case['threshold']:.2f}")
    say(f"\nEverything is in the project {name!r}. See it at {open_url}/ui/ with {keys['reviewer']}")
    return 0 if (fixed_code, broken_code) == (0, 1) else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ledger-entrypoint demo", allow_abbrev=False)
    p.add_argument("--auto", action="store_true", help="approve every case instead of waiting for you")
    p.add_argument("--api-url", default=os.environ.get("LEDGER_DEMO_API_URL", "http://api:8080"))
    p.add_argument("--open-url", default="http://127.0.0.1:8080", help="the address to show you")
    args = p.parse_args(argv)
    try:
        return run(os.environ["LEDGER_DATABASE_URL"], args.api_url, args.open_url, args.auto)
    except (LedgerError, psycopg.OperationalError) as exc:
        print(f"Could not reach Ledger: {exc}\nStart it first: docker compose up -d --build", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
