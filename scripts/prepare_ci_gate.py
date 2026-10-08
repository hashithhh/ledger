"""Prepare a fresh CI-only project with synthetic path-loop regression cases.

The reviewer is simulated for this fixture. Never use this script on a real
review queue or claim the fixture as L2, L3, L5b, or Nexus dogfooding.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from ledger.client import LedgerClient
from ledger.examples.seeded_agent import SeededAgent
from ledger.workload import load_workload, run_workload

ROOT = Path(__file__).resolve().parents[1]


def prepare(url: str, api_key: str, *, timeout: float = 60) -> int:
    workload = load_workload(ROOT / "workloads/synthetic-helpdesk.json")
    with LedgerClient(url, api_key) as client:
        existing = client.request("GET", "/v1/regressions?state=promoted")["items"]
        pending = client.request("GET", "/v1/regressions/pending")["items"]
        if existing or pending:
            raise RuntimeError("CI gate preparation requires a fresh, disposable project")
        run_workload(
            workload, SeededAgent(["path_loop"], rate=1.0), client, run_label="ci-action-synthetic", limit=3
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            pending = client.request("GET", "/v1/regressions/pending")["items"]
            if len(pending) == 3:
                break
            time.sleep(0.2)
        else:
            raise RuntimeError(f"expected 3 synthetic path-loop cases; observed {len(pending)}")
        if any(case["scorer"] != "path_efficiency" for case in pending):
            raise RuntimeError("unexpected scorer in the disposable CI suite")
        for case in pending:
            client.request(
                "POST",
                f"/v1/regressions/{case['id']}/promote",
                json={
                    "expected_behaviour": "SYNTHETIC: search the handbook once, then answer from the result.",
                    "reason": "CI fixture with simulated reviewer; not a human-labelled measurement",
                },
            )
    return len(pending)


if __name__ == "__main__":
    count = prepare(os.environ["LEDGER_URL"], os.environ["LEDGER_API_KEY"])
    print(f"Prepared {count} SYNTHETIC cases; reviewer simulated.")
