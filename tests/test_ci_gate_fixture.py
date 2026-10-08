"""The Action's synthetic fixture is prepared over HTTP against a real worker."""

import runpy

import pytest
from conftest import ROOT, _app, live_server, make_project
from test_cli_run import Worker

from ledger import cli

prepare = runpy.run_path(str(ROOT / "scripts/prepare_ci_gate.py"))["prepare"]


def test_ci_fixture_drives_pass_and_regression_and_refuses_reuse(db_url, monkeypatch, tmp_path):
    _, key = make_project(db_url, "ci-action-test", store_content=True)
    with live_server(_app(db_url, scorers=("path_efficiency",), cold_start_min_samples=0)) as url:
        with Worker(db_url):
            assert prepare(url, key) == 3
            with pytest.raises(RuntimeError, match="fresh"):
                prepare(url, key)
            monkeypatch.setenv("LEDGER_URL", url)
            monkeypatch.setenv("LEDGER_API_KEY", key)
            monkeypatch.setenv("LEDGER_SEEDED_REGRESSIONS", "")
            args = [
                "run",
                "--agent",
                "ledger.examples.seeded_agent:agent",
                "--documents",
                "workloads/synthetic-helpdesk.json",
                "--timeout",
                "30",
                "--report",
                str(tmp_path / "report.json"),
            ]
            assert cli.main(args) == 0
            monkeypatch.setenv("LEDGER_SEEDED_REGRESSIONS", "path_loop")
            monkeypatch.setenv("LEDGER_SEEDED_RATE", "1.0")
            assert cli.main(args) == 1
