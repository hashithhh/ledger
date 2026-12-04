"""Exercise the Nexus runbook on isolated services, including its promoted-suite check and Action command."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml
from conftest import _app, live_server, make_project
from fastapi import FastAPI
from test_cli_run import Worker

from ledger.bench import l5b
from ledger.bench.fake_judge_server import start_fake_judge
from ledger.client import LedgerClient
from ledger.config import Settings

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def nexus_suite(db_url, tmp_path):
    rows = [
        json.loads(line)
        for line in (ROOT / "probe/tests/fixtures/FAKE_turns.jsonl").read_bytes().splitlines()
    ]
    app = FastAPI()

    @app.post("/api/v1/agents/query")
    def query(body: dict):
        assert body["query"] == rows[0]["question"]
        return {"response": rows[0]["answer"], "agent_name": "fixture", "model_used": "fixture-agent"}

    judge = start_fake_judge((0, 0))
    settings = dict(
        scorers=("task_completion",),
        cold_start_min_samples=0,
        judge_base_url=judge.url,
        judge_model="fixture-judge",
        judge_temperature="0.3",
    )
    try:
        with live_server(_app(db_url, **settings)) as url, live_server(app) as nexus:
            _, key = make_project(db_url, "fake-nexus")
            worker = Worker(db_url)
            worker.settings = Settings(database_url=db_url, **settings)
            env = dict(
                os.environ,
                LEDGER_URL=url,
                LEDGER_API_KEY=key,
                NEXUS_QUERY_URL=nexus + "/api/v1/agents/query",
                NEXUS_API_TOKEN="fixture",
                NEXUS_MODEL="fixture-agent",
            )
            workload = tmp_path / "fixture.json"
            workload.write_text(
                json.dumps(
                    dict(
                        name="fixture",
                        dataset="fixture",
                        documents=[],
                        questions=[{"id": "q1", "question": rows[0]["question"]}],
                    )
                )
            )
            with worker, LedgerClient(url, key) as client:
                subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "ledger.workload",
                        str(workload),
                        "--run-label",
                        "fixture",
                        "--agent",
                        "ledger.adapters.nexus_agent:agent",
                        "--ledger-url",
                        url,
                        "--api-key-env",
                        "LEDGER_API_KEY",
                    ],
                    check=True,
                    env=env,
                )
                client.ingest(
                    {
                        "trace_id": "FAKE-seed",
                        "turns": [{"turn_index": 0, "input": rows[0]["question"], "output": "FAKE_SCORE=0"}],
                    }
                )
                deadline = time.monotonic() + 15
                while not (pending := client.request("GET", "/v1/regressions/pending")["items"]):
                    assert time.monotonic() < deadline
                    time.sleep(0.05)
                client.request(
                    "POST",
                    f"/v1/regressions/{pending[0]['id']}/promote",
                    json={"expected_behaviour": rows[0]["answer"], "reason": "FAKE suite"},
                )
                yield env
    finally:
        judge.stop()


def test_nexus_gate(nexus_suite, tmp_path):
    workflow = yaml.safe_load((ROOT / "docs/examples/nexus-ledger-gate.yml").read_text())
    steps = workflow["jobs"]["gate"]["steps"]
    # Run the deployed suite check against this disposable project. The client is installed by the test job.
    check = next(
        s["run"].partition("python - <<'PY'\n")[2].rsplit("\nPY", 1)[0]
        for s in steps
        if "Install Ledger" in s.get("name", "")
    )
    assert "promoted" in check
    subprocess.run([sys.executable, "-c", check], env=nexus_suite, check=True)
    report = tmp_path / "gate.json"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "ledger.cli",
            "run",
            "--agent",
            "ledger.adapters.nexus_agent:agent",
            "--report",
            str(report),
            "--github",
        ],
        env=nexus_suite,
        check=True,
    )
    run = json.loads(report.read_bytes())
    assert run["state"] == "passed" and run["summary"]["passed"] == 1


def test_l5b_trial_artifact(nexus_suite, tmp_path, monkeypatch):
    out = tmp_path / "result"
    env = dict(
        nexus_suite,
        NEXUS_REVISION="fixture-revision",
        L5B_CAMPAIGN="fixture-campaign",
        GITHUB_RUN_ID="1",
        GITHUB_SHA="fixture-ledger-ref",
    )
    for name in (
        "LEDGER_URL",
        "LEDGER_API_KEY",
        "NEXUS_QUERY_URL",
        "NEXUS_API_TOKEN",
        "NEXUS_MODEL",
        "NEXUS_REVISION",
        "L5B_CAMPAIGN",
        "GITHUB_RUN_ID",
        "GITHUB_SHA",
    ):
        monkeypatch.setenv(name, env[name])
    monkeypatch.setattr(l5b, "FREE_TIER_MIN_INTERVAL", 0)
    args = ["trial", "--number", "1", "--out-dir", str(out), "--free-tier-cases"]
    with pytest.raises(ValueError, match="quota plan expects 2 promoted cases, found 1"):
        l5b.main([*args, "2"])
    assert (
        l5b.main(["trial", "--number", "1", "--out-dir", str(tmp_path / "valid"), "--free-tier-cases", "1"])
        == 0
    )
    trial = json.loads((tmp_path / "valid" / "trial-1.json").read_bytes())
    assert (trial["trial"], trial["state"], trial["cases"], trial["k"], trial["min_passes"]) == (
        1,
        "passed",
        1,
        3,
        2,
    )
    assert trial["models_reported"] == ["fixture-agent"]
    assert trial["campaign"] == "fixture-campaign" and trial["ci_run"] == "1"
