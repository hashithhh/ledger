"""Thin CLI correctness on native localhost PostgreSQL/API; no Docker or GPU."""

import json

import pytest
from conftest import live_server, make_project
from perf_support import perf_payload

from ledger import cli
from ledger.api.app import create_app
from ledger.config import Settings


def test_perf_cli_help_needs_no_server_or_key(capsys):
    with pytest.raises(SystemExit) as caught:
        cli.main(["perf", "--help"])
    assert caught.value.code == 0 and "record" in capsys.readouterr().out


def test_native_cli_record_review_run_and_diff_use_http_only(db_url, monkeypatch, tmp_path, capsys):
    _, key = make_project(db_url, "perf-native", label="native-reviewer")
    monkeypatch.setenv("LEDGER_API_KEY", key)
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps(perf_payload(propose=True)))
    app = create_app(Settings(database_url=db_url, cold_start_min_samples=0))
    with live_server(app) as url:
        prefix = ["--url", url, "--retries", "0", "perf"]
        assert cli.main([*prefix, "record", str(baseline), "--json"]) == 0
        cid = json.loads(capsys.readouterr().out)["case_id"]
        assert (
            cli.main(
                [
                    *prefix,
                    "promote",
                    str(cid),
                    "--expected",
                    "SYNTHETIC contract",
                    "--reason",
                    "CORRECTNESS ONLY",
                ]
            )
            == 0
        )
        capsys.readouterr()
        ids = []
        for offset, rates, code in ((1000, (100, 100, 100), 0), (2000, (90, 90, 90), 1)):
            path = tmp_path / f"replay-{offset}.json"
            path.write_text(json.dumps(perf_payload(offset=offset, rates=rates)))
            assert cli.main([*prefix, "run", "--evidence", str(path), "--json"]) == code
            ids.append(json.loads(capsys.readouterr().out)["run"]["id"])
        assert cli.main([*prefix, "diff", *map(str, ids), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["rate_b"] == 90


def test_perf_cli_missing_file_or_key_errors_never_pass(monkeypatch, capsys):
    monkeypatch.delenv("LEDGER_API_KEY", raising=False)
    assert cli.main(["perf", "record", "missing.json"]) == 2
    monkeypatch.setenv("LEDGER_API_KEY", "synthetic")
    assert cli.main(["--retries", "0", "perf", "record", "missing.json"]) == 2
    assert "error" in capsys.readouterr().err
