"""`ledger run` (vault 4.1, 4.3): the CI gate from the client side, end to end on a live API.

Promoted cases come from the seeded agent's path_loop failures; the gate then re-runs the agent-under-
test on each case's stored input, with and without the regression. A background worker scores.
"""

import json
import threading
from pathlib import Path

import pytest
from conftest import _app, live_server, make_project

from ledger import cli
from ledger import workload as wl
from ledger.client import LedgerClient
from ledger.config import Settings
from ledger.db import make_pool
from ledger.examples.seeded_agent import SeededAgent
from ledger.scoring import build_handler
from ledger.worker import run_once

ROOT = Path(__file__).resolve().parents[1]
DOCS = str(ROOT / "workloads" / "synthetic-helpdesk.json")
AGENT = "ledger.examples.seeded_agent:agent"
SETTINGS = dict(scorers=("path_efficiency",), cold_start_min_samples=0)


class Worker:
    def __init__(self, db_url):
        self.settings = Settings(database_url=db_url, poll_interval_s=0.05, **SETTINGS)
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def _loop(self):
        handler = build_handler(self.settings)
        with make_pool(self.settings) as pool:
            pool.wait()
            while not self.stop.is_set():
                if not run_once(pool, handler, "cli-test-worker", self.settings):
                    self.stop.wait(0.05)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join(10)


@pytest.fixture
def gate(db_url, monkeypatch):
    """A live API whose project has three promoted path_loop cases from the seeded agent."""
    _, key = make_project(db_url, "demo", store_content=True, label="ci")
    workload = wl.load_workload(DOCS)
    with live_server(_app(db_url, **SETTINGS)) as base_url:
        with LedgerClient(base_url, key) as client, Worker(db_url):
            wl.run_workload(workload, SeededAgent(["path_loop"]), client, run_label="prod", limit=3)
            for _ in range(200):
                pending = client.request("GET", "/v1/regressions/pending")["items"]
                if len(pending) == 3:
                    break
                threading.Event().wait(0.05)
            decision = {"expected_behaviour": "FAKE: one search, then answer", "reason": "FAKE loop"}
            for c in pending:
                client.request("POST", f"/v1/regressions/{c['id']}/promote", json=decision)
        monkeypatch.setenv("LEDGER_URL", base_url)
        monkeypatch.setenv("LEDGER_API_KEY", key)
        yield db_url, [c["id"] for c in pending]


def _run(tmp_path, *extra, agent=AGENT):
    report = tmp_path / "report.json"
    args = ["run", "--agent", agent, "--documents", DOCS, "--timeout", "60", "--report", str(report), *extra]
    code = cli.main(args)
    return code, json.loads(report.read_text(encoding="utf-8")) if report.exists() else None


def test_fixed_agent_passes_the_gate_exit_0(gate, tmp_path, monkeypatch, capsys):
    db_url, ids = gate
    monkeypatch.setenv("LEDGER_SEEDED_REGRESSIONS", "")
    with Worker(db_url):
        code, report = _run(tmp_path, "--label", "fixed")
    assert code == 0
    assert report["state"] == "passed" and [c["case_id"] for c in report["cases"]] == ids
    assert "PASSED" in capsys.readouterr().out


def test_reintroduced_failure_blocks_exit_1_and_names_the_cases(gate, tmp_path, monkeypatch, capsys):
    db_url, ids = gate
    monkeypatch.setenv("LEDGER_SEEDED_REGRESSIONS", "path_loop")
    with Worker(db_url):
        code, report = _run(tmp_path)
    assert code == 1 and report["state"] == "regressed" and report["failing_cases"] == ids
    out = capsys.readouterr().out
    assert "REGRESSED" in out and all(f"case #{i}" in out for i in ids)
    assert "FAKE: one search, then answer" in out  # the expected behaviour the agent broke


def test_an_agent_that_crashes_fails_the_cases_exit_1(gate, tmp_path):
    """json.loads(question_dict, documents) raises TypeError each call: crashes fail, never pass."""
    db_url, ids = gate
    with Worker(db_url):
        code, report = _run(tmp_path, agent="json:loads")
    assert code == 1 and report["failing_cases"] == ids
    assert all(a["status"] == "agent_error" for c in report["cases"] for a in c["attempts"])


def test_no_worker_times_out_with_exit_2(gate, monkeypatch, capsys):
    monkeypatch.setenv("LEDGER_SEEDED_REGRESSIONS", "")
    code = cli.main(["run", "--agent", AGENT, "--documents", DOCS, "--timeout", "2", "--poll", "0.2"])
    assert code == 2 and "not decided" in capsys.readouterr().err


def test_an_unloadable_agent_or_corpus_exits_2_before_starting_a_run(gate, capsys):
    assert cli.main(["run", "--agent", "no.such.module:agent"]) == 2
    assert cli.main(["run", "--agent", AGENT, "--documents", str(ROOT / "workloads" / "missing.json")]) == 2
    assert "error" in capsys.readouterr().err.lower()
