"""Rehearsals use fake transports/time only here; no GPU, PowerShell or Ollama is invoked."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from perf_support import perf_payload

from ledger import perf_runners
from ledger.api.deps import require_identity
from ledger.api.performance import router
from ledger.perf_cli import dispatch
from ledger.perf_contract import PerfContract
from ledger.perf_fake import Scenario, VirtualEnv, fake_contract
from ledger.perf_labels import REHEARSAL_LABEL, REHEARSAL_WORKLOAD
from ledger.perf_manifest import file_sha256, load_json, runner_hashes
from ledger.perf_preflight import fake_checklist, journal_estimate
from ledger.perf_protocol import POST_IDLE_S, run_once

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/perf/setup.py"


@pytest.fixture(scope="module")
def rehearsals(tmp_path_factory):
    scratch = tmp_path_factory.mktemp("rehearsals")
    outputs = {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(perf_runners, "SCRATCH", scratch)
        for short in (False, True):
            args = ["rehearse", "--out-root", str(scratch), "--dry-run"]
            if short:
                args.append("--short")
            assert perf_runners.main_setup(args, script=SCRIPT) == 0
        for path in scratch.glob("rehearsal-*/rehearsal.json"):
            document = json.loads(path.read_text())
            outputs[document["short"]] = path.parent, document
    return outputs


@pytest.mark.parametrize("short,count", [(False, 12), (True, 4)])
def test_rehearsal_exact_protocol_counts_and_all_artifacts_labelled(rehearsals, short, count):
    directory, report = rehearsals[short]
    assert report["verdict"] == "COMPLETED_NOT_EVIDENCE"
    assert report["synthetic_transport"] is True
    assert len([r for r in report["requests"] if r["phase"] == "steady"]) == 3 * count
    assert [r["phase"] for r in report["requests"]].count("cold") == 1
    assert report["meta"]["warmup"]["stable"]
    assert report["meta"]["warmup"]["count"] >= 6
    assert len([r for r in report["requests"] if r["phase"] == "first_after_idle_60s"]) == 1
    assert report["core_result"]["decision"]["exit_code"] == 2
    assert "contract_unbound" in report["core_result"]["decision"]["reasons"]
    for artifact in directory.iterdir():
        assert b"\r" not in artifact.read_bytes()
        for row in (
            artifact.read_text().splitlines() if artifact.suffix == ".jsonl" else [artifact.read_text()]
        ):
            document = json.loads(row)
            assert document["label"] == REHEARSAL_LABEL
            assert document["rehearsal"] is True and document["fake"] is True
            assert (
                document["closed_file_status"]
                == load_json(ROOT / "src/ledger/perf_closed_processes.json")["status"]
            )


def test_short_cuts_only_scored_work_and_retains_every_manifest_attempt(rehearsals):
    full, short = rehearsals[False][1], rehearsals[True][1]
    assert full["contract_snapshot"] == short["contract_snapshot"]
    assert [r for r in full["requests"] if r["phase"] != "steady"][:7] == [
        r for r in short["requests"] if r["phase"] != "steady"
    ][:7]
    for attempt in range(1, 4):
        ids = [r["prompt_id"] for r in short["requests"] if r["prompt_id"].startswith(f"a{attempt}-")]
        assert ids == [f"a{attempt}-p{i:02d}" for i in range(1, 5)]
    assert "invalid_measurement" in short["core_result"]["decision"]["reasons"]

    def diagnostics(report):
        return [r for r in report["requests"] if r["phase"] in {"first_after_idle_60s", "wake", "after_wake"}]

    def untimed(requests):
        return [{k: v for k, v in r.items() if k not in {"started_at", "ended_at"}} for r in requests]

    assert len(diagnostics(short)) == 3
    assert untimed(diagnostics(full)) == untimed(diagnostics(short))
    for report in (full, short):
        last_scored = [r for r in report["requests"] if r["phase"] == "steady"][-1]
        idle = diagnostics(report)[0]["started_at"] - last_scored["ended_at"]
        assert idle == pytest.approx(POST_IDLE_S)
    cadence = ("first_sample_after_s", "max_receipt_gap_s", "mean_period_s", "p95_period_s")
    for channel in ("gpu", "host", "residency"):
        assert full["telemetry"][channel]["failure"] is short["telemetry"][channel]["failure"] is None
        for key in cadence:
            assert short["telemetry"][channel][key] == pytest.approx(full["telemetry"][channel][key])


def test_rehearsal_hashes_liveness_activity_and_journal_sizes(rehearsals):
    directory, report = rehearsals[False]
    manifest = json.loads((directory / "rehearsal-manifest.json").read_text())
    assert report["manifest_sha256"] == file_sha256(directory / "rehearsal-manifest.json")
    assert manifest["files"] == runner_hashes(ROOT)
    assert manifest["binding_required"] is False
    assert report["journal_sizes_bytes"] == {
        "rehearsal.journal.jsonl": (directory / "rehearsal.journal.jsonl").stat().st_size
    }
    assert report["journal_sha256"] == file_sha256(directory / "rehearsal.journal.jsonl")
    assert set(report["telemetry"]) == {"gpu", "host", "residency"}
    for channel in report["telemetry"].values():
        assert channel["samples"] > 0
        assert set(channel) >= {
            "first_sample_after_s",
            "max_receipt_gap_s",
            "mean_period_s",
            "p95_period_s",
            "tail_gap_s",
        }
    assert set(report["meta"]["owner_activity"]) == {"warmup", "scored"}
    assert report["total_wall_s"] > 0


def test_rehearsal_prints_liveness_and_owner_summary(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(perf_runners, "SCRATCH", tmp_path)
    assert (
        perf_runners.main_setup(
            ["rehearse", "--dry-run", "--short", "--out-root", str(tmp_path)], script=SCRIPT
        )
        == 0
    )
    text = capsys.readouterr().out
    for expected in (
        REHEARSAL_LABEL,
        "SHORT",
        "verdict:",
        "channel | samples",
        "gpu |",
        "host |",
        "residency |",
        "p95_period_s",
        "owner activity:",
        "total wall time:",
        "journal sizes on disk:",
    ):
        assert expected in text


@pytest.mark.parametrize("dry", [False, True])
def test_rehearsal_guard_applies_before_providers_even_in_dry_mode(tmp_path, monkeypatch, dry):
    monkeypatch.setattr(perf_runners, "SCRATCH", tmp_path / "scratchpad")
    args = ["rehearse", "--out-root", str(tmp_path / "outside")]
    if dry:
        args.append("--dry-run")
    assert perf_runners.main_setup(args, script=SCRIPT) == 2
    assert not (tmp_path / "outside").exists()


def environment(*, rehearsal, export=None):
    contract = replace(
        fake_contract(),
        model_export_sha256=export,
        workload_id=REHEARSAL_WORKLOAD if rehearsal else PerfContract().workload_id,
    )
    start = datetime(2026, 11, 2, tzinfo=UTC)
    virtual = VirtualEnv(contract, Scenario(), utc_start=start, boot_time=start)
    env = virtual.environment(contract, fake_checklist(contract, rebooted=None), None)
    env.rehearsal = rehearsal
    return env


def test_no_frozen_contract_or_export_pin_needed_only_in_rehearsal():
    capture = run_once(environment(rehearsal=True), scored_requests_per_attempt=4)
    assert not capture.infra and len(capture.evidence.attempts) == 3
    assert capture.meta["observed_model_export_sha256"] == fake_contract().model_export_sha256
    capture = run_once(environment(rehearsal=False))
    assert capture.infra == ["model_export_changed"]


@pytest.mark.parametrize("memory", [100, 156, 275, 900])
def test_amendment_4_closed_app_vram_reaches_the_whole_protocol_with_fakes(memory):
    contract = replace(fake_contract(), workload_id=REHEARSAL_WORKLOAD)
    start = datetime(2026, 11, 2, tzinfo=UTC)
    virtual = VirtualEnv(contract, Scenario(idle_memory_mib=memory), utc_start=start, boot_time=start)
    env = virtual.environment(contract, fake_checklist(contract, rebooted=None), None)
    env.rehearsal = True
    capture = run_once(env)
    assert capture.infra == [] and capture.preflight == []
    assert capture.meta["waits"]["vram_settle"]["timed_out"] is False
    assert capture.evidence.preload_memory_mib == memory
    assert [len(attempt) for attempt in capture.evidence.attempts] == [12, 12, 12]
    assert [r["phase"] for r in capture.requests][-3:] == ["first_after_idle_60s", "wake", "after_wake"]


def test_rehearsal_still_refuses_an_explicit_changed_export_pin():
    capture = run_once(environment(rehearsal=True, export="0" * 64))
    assert capture.infra == ["model_export_changed"]


@pytest.mark.parametrize("rehearsal", [False, True])
def test_rehearsal_flag_and_workload_identity_must_match(rehearsal):
    env = environment(rehearsal=rehearsal)
    env.rehearsal = not rehearsal  # The flag without the identity, or the identity without the flag.
    with pytest.raises(ValueError, match="non-importable rehearsal workload identity"):
        run_once(env)


def test_normal_protocol_cannot_shorten_scored_requests():
    with pytest.raises(ValueError, match="only a labelled rehearsal"):
        run_once(environment(rehearsal=False), scored_requests_per_attempt=4)


@pytest.mark.parametrize("location", ["envelope", "snapshot", "evidence", "artifact"])
def test_api_refuses_rehearsals_even_with_real_pins_and_owner_source(location):
    payload = perf_payload()
    if location == "envelope":
        payload["label"] = REHEARSAL_LABEL
    elif location == "snapshot":
        contract = replace(
            PerfContract.from_snapshot(payload["contract_snapshot"]), workload_id=REHEARSAL_WORKLOAD
        )
        payload["contract_snapshot"] = contract.to_snapshot()
        payload["evidence"]["contract_sha256"] = contract.sha256
    elif location == "evidence":
        payload["evidence"]["rehearsal"] = True
    else:
        payload["artifacts"][0]["uri"] = "rehearsal://" + REHEARSAL_LABEL
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_identity] = lambda: None
    with TestClient(app) as client:
        response = client.post("/v1/perf/records", json=payload)
    assert response.status_code == 422
    assert "rehearsal artifacts" in response.text


@pytest.mark.parametrize("command", ["record", "run"])
def test_all_cli_imports_refuse_before_any_http_call(rehearsals, command):
    class NoNetwork:
        def request(self, *args, **kwargs):
            pytest.fail("a rehearsal import must not create a run or submit a record")

    args = SimpleNamespace(perf_cmd=command, evidence=str(rehearsals[False][0] / "rehearsal.json"))
    assert dispatch(NoNetwork(), args) == 2


def test_runner_input_loader_refuses_rehearsal_outputs(rehearsals):
    with pytest.raises(ValueError, match="rehearsal artifacts"):
        load_json(rehearsals[False][0] / "rehearsal-manifest.json")


def test_collected_rehearsal_is_refused_at_http_boundary(rehearsals):
    report = rehearsals[False][1]
    payload = {
        "contract_snapshot": report["contract_snapshot"],
        "evidence": report["evidence"],
        "artifacts": [{"uri": "file:///rehearsal.journal.jsonl", "sha256": report["journal_sha256"]}],
        "source": "owner",
    }
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_identity] = lambda: None
    with TestClient(app) as client:
        response = client.post("/v1/perf/records", json=payload)
    assert response.status_code == 422 and "rehearsal artifacts" in response.text


def test_stalled_channel_is_retained_and_reported_as_incomplete(tmp_path, monkeypatch, capsys):
    from ledger import perf_rehearsal

    original = perf_rehearsal.VirtualEnv

    def stalled(contract, scenario, **kwargs):
        return original(contract, replace(scenario, gpu_stall_at=5), **kwargs)

    monkeypatch.setattr(perf_rehearsal, "VirtualEnv", stalled)
    monkeypatch.setattr(perf_runners, "SCRATCH", tmp_path)
    assert perf_runners.main_setup(["rehearse", "--dry-run", "--out-root", str(tmp_path)], script=SCRIPT) == 2
    report = json.loads(next(tmp_path.glob("rehearsal-*/rehearsal.json")).read_text())
    assert report["verdict"] == "INCOMPLETE_NOT_EVIDENCE"
    assert "gpu_stalled" in report["infra"]
    assert report["telemetry"]["gpu"]["failure"] is not None
    assert "INCOMPLETE_NOT_EVIDENCE" in capsys.readouterr().out


def test_short_disk_plan_changes_only_scored_deadlines():
    contract = PerfContract()
    full = journal_estimate(contract, [{"attempts": 3, "prefill": False}])
    short = journal_estimate(contract, [{"attempts": 3, "prefill": False, "scored_requests_per_attempt": 4}])
    assert full["planned_seconds"] - short["planned_seconds"] == 3 * (12 - 4) * 120
