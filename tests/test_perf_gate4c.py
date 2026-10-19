"""Gate 4c report-only telemetry and session refusals. Fakes only, no Windows APIs."""

import base64
import json
import subprocess
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from test_perf_host_smoke import ROW

from ledger import perf_preflight, perf_runners
from ledger.perf_contract import MemoryInterval, Residency
from ledger.perf_fake import ZONE, Scenario, VirtualEnv, fake_contract
from ledger.perf_loop import (
    HOST_LOOP_SCRIPT,
    LoopReader,
    Telemetry,
    activity_summary,
    host_loop_argv,
    parse_host_line,
)
from ledger.perf_manifest import build_manifest, verify_manifest
from ledger.perf_preflight import fake_checklist, journal_estimate, session_preflight
from ledger.perf_protocol import gate_result, run_once

ROOT = Path(__file__).resolve().parents[1]


def host_reader(times_and_activity, *, started=0.0, ended=20.0):
    reader = LoopReader("host", (), parse_host_line, max_gap_s=3, startup_s=15, clock=lambda: ended)
    reader.started_at = started
    for timestamp, activity in times_and_activity:
        reader.feed(json.dumps(ROW | activity), timestamp)
    return reader


def test_activity_source_compiles_once_and_contains_only_report_only_api_calls():
    script = base64.b64decode(host_loop_argv("ollama.exe")[4]).decode("utf-16-le")
    assert script.isascii()
    assert script.count("Add-Type") == 1
    assert script.index("Add-Type") < script.index("try { while ($true)")
    assert "GetLastInputInfo" in script and "GetForegroundWindow" in script
    assert "GetWindowThreadProcessId" in script and "GetWindowText" not in script
    assert "unchecked((uint)Environment.TickCount)" in script
    assert "unchecked(now - last) / 1000.0" in script
    assert "$processes[[int]$foregroundPid].ProcessName" in script
    assert "catch { $row.idle_input_s = $null }" in script
    assert "catch { $row.foreground_process = $null }" in script
    assert "catch { $activityReady = $false }" in script


@pytest.mark.parametrize("now,last,seconds", [(250, 0xFFFFFF06, 0.5), (0, 0xFFFFFFFF, 0.001)])
def test_fake_host_wraparound_trace_and_pinned_unsigned_arithmetic(now, last, seconds):
    # Oracle for the C# unchecked uint subtraction pinned above; no actual input API called.
    elapsed = ((now - last) & 0xFFFFFFFF) / 1000.0
    assert elapsed == seconds
    assert "unchecked(now - last) / 1000.0" in HOST_LOOP_SCRIPT
    reader = host_reader([(1, {"idle_input_s": elapsed, "foreground_process": "Claude"})])
    assert reader.details[0]["idle_input_s"] == seconds
    assert activity_summary(reader, {"scored": (0, 2)})["scored"]["owner_input_detected"]


@pytest.mark.parametrize("idle,foreground", [(None, None), (-1, []), (True, 42), ("bad", {})])
def test_activity_failure_or_bad_optional_fields_never_change_guard_readability(idle, foreground):
    sample, detail = parse_host_line(
        json.dumps(ROW | {"idle_input_s": idle, "foreground_process": foreground}), 1.0
    )
    assert sample.counters_readable
    assert detail["idle_input_s"] is None and detail["foreground_process"] is None
    assert parse_host_line(json.dumps(ROW), 1.0)[0] == sample  # Retained old journal shape.


def test_activity_summary_separates_phases_and_discloses_missing_fields():
    reader = host_reader(
        [
            (1, {"idle_input_s": 100, "foreground_process": "Terminal"}),
            (3, {"idle_input_s": 0.5, "foreground_process": "Claude"}),
            (10, {"idle_input_s": 7.5, "foreground_process": "Terminal"}),
            (12, {"idle_input_s": None, "foreground_process": None}),
        ]
    )
    result = activity_summary(reader, {"warmup": (0, 5), "scored": (10, 15), "absent": None})
    assert result["warmup"] == {
        "owner_input_detected": True,
        "min_idle_input_s": 0.5,
        "foreground_processes": ["Claude", "Terminal"],
        "samples": 2,
        "samples_with_idle_input": 2,
    }
    assert result["scored"]["owner_input_detected"] is False
    assert result["scored"]["min_idle_input_s"] == 7.5
    assert result["scored"]["samples_with_idle_input"] == 1
    assert result["absent"]["min_idle_input_s"] is None


def virtual_run(*, input_detected=False, handler=None, baseline=None):
    contract = fake_contract()
    if baseline is not None:
        contract = replace(
            contract,
            baseline_decode_tps=baseline,
            expected_residency=Residency("ollama-ps-text/v1:100% GPU", "ollama-ps-text/v1:3.9 GB"),
            loaded_memory_interval=MemoryInterval(4400, 4400),
            binding_reference="FAKE correctness-only binding",
        )
    start = datetime(2026, 11, 1, tzinfo=ZONE)
    virtual = VirtualEnv(contract, Scenario(), utc_start=start, boot_time=start)
    original = virtual._host_line
    if input_detected:
        virtual._host_line = lambda: json.dumps(
            json.loads(original()) | {"idle_input_s": 0.0, "foreground_process": "Claude"}
        )
    if handler:
        virtual.handler = handler(virtual.handler)
    env = virtual.environment(contract, fake_checklist(contract, rebooted=True), None)
    return run_once(env), virtual


@pytest.mark.parametrize("baseline,exit_code", [(None, 2), (60, 0), (70, 1)])
def test_detected_owner_input_does_not_change_decision_evidence_or_exit(baseline, exit_code):
    quiet, _ = virtual_run(baseline=baseline)
    active, _ = virtual_run(input_detected=True, baseline=baseline)
    assert active.meta["owner_activity"]["warmup"]["owner_input_detected"] is True
    assert active.meta["owner_activity"]["scored"]["owner_input_detected"] is True
    assert quiet.meta["owner_activity"]["scored"]["samples_with_idle_input"] == 0
    assert gate_result(active) == gate_result(quiet)
    assert gate_result(active)["decision"]["exit_code"] == exit_code
    assert active.evidence_document == quiet.evidence_document


def test_every_channel_records_cadence_and_frozen_tail_before_teardown():
    reader = host_reader([(11, {}), (12, {}), (14, {}), (17, {})], started=10, ended=18)
    telemetry = Telemetry(reader, reader, reader)
    telemetry.stop()
    record = telemetry.record()["host"]
    assert record["samples"] == 4 and record["first_sample_after_s"] == 1
    assert record["max_receipt_gap_s"] == 3
    assert record["p95_period_s"] == pytest.approx(2.9)
    assert record["mean_period_s"] == 2 and record["tail_gap_s"] == 1
    capture, _ = virtual_run()
    for name in ("gpu", "host", "residency"):
        assert capture.telemetry[name]["samples"] > 1
        assert capture.telemetry[name]["first_sample_after_s"] is not None
        assert capture.telemetry[name]["p95_period_s"] is not None


@pytest.mark.parametrize("times", [[], [(11, {})]])
def test_liveness_no_period_is_null_not_fabricated(times):
    reader = host_reader(times, started=10, ended=12)
    telemetry = Telemetry(reader, reader, reader)
    telemetry.stop()
    record = telemetry.record()["host"]
    assert record["max_receipt_gap_s"] is None
    assert record["p95_period_s"] is None and record["mean_period_s"] is None
    assert record["tail_gap_s"] == (1 if times else 2)


def process_runner(names):
    def run(argv, *, timeout):
        assert argv[0] == "powershell.exe" and timeout == 3.0
        source = base64.b64decode(argv[4]).decode("utf-16-le")
        assert "Get-Process" in source and "ProcessName" in source
        return subprocess.CompletedProcess(argv, 0, json.dumps(names), "")

    return run


PLAN = [{"attempts": 3, "prefill": False}]


def resource_check(tmp_path, names, *, free=10**12, closed_file=None):
    return session_preflight(
        fake_contract(),
        tmp_path / "not-created" / "output",
        PLAN,
        runner=process_runner(names),
        disk_usage=lambda path: SimpleNamespace(free=free),
        closed_file=closed_file,
    )


@pytest.mark.parametrize(
    "name",
    [
        "RadeonSoftware",
        "NVIDIA Share",
        "Rainmeter",
        "NitroSense",
        "QuickPanel",
        "CLAUDE.EXE",
        "ChatGPT Classic",
        "WhatsApp.Root",
    ],
)
def test_each_observed_closed_app_refuses(tmp_path, name):
    with pytest.raises(ValueError, match="closed_processes_running"):
        resource_check(tmp_path, [name])


def test_closed_app_pass_never_denies_ollama_tray_or_required_services(tmp_path):
    result = resource_check(tmp_path, ["ollama", "ollama app", "AMDRSServ", "explorer"])
    assert result["closed_processes_running"] == []
    assert result["disk_free_bytes"] >= result["disk_required_bytes"]
    assert not (tmp_path / "not-created").exists()


@pytest.mark.parametrize("bad", ["ollama.exe", "ollama app.exe", "OLLAMA APP.EXE"])
def test_deny_file_cannot_include_ollama_or_tray(tmp_path, bad):
    path = tmp_path / "closed.json"
    document = json.loads(perf_preflight.CLOSED_PROCESSES.read_text(encoding="utf-8"))
    document["processes"][0]["executable"] = bad
    path.write_text(json.dumps(document), encoding="utf-8", newline="\n")
    with pytest.raises(ValueError, match="Ollama"):
        resource_check(tmp_path, [], closed_file=path)


@pytest.mark.parametrize("names", [None, "Claude", [None], [3]])
def test_process_snapshot_unreadable_refuses(tmp_path, names):
    with pytest.raises(ValueError, match="process_snapshot_unreadable"):
        resource_check(tmp_path, names)


def test_process_command_failure_and_missing_deny_file_refuse(tmp_path):
    with pytest.raises(ValueError, match="closed_processes_unreadable"):
        resource_check(tmp_path, [], closed_file=tmp_path / "missing.json")

    def fail(*args, **kw):
        raise subprocess.TimeoutExpired("fake", 3)

    with pytest.raises(ValueError, match="process_snapshot_unreadable"):
        session_preflight(fake_contract(), tmp_path, PLAN, runner=fail)


def test_disk_estimate_covers_planned_session_and_exact_two_times_boundary(tmp_path):
    estimate = journal_estimate(fake_contract(), PLAN)
    seconds = estimate["planned_seconds"]
    assert estimate["host_samples"] >= seconds
    assert estimate["gpu_samples"] >= 4 * seconds
    assert estimate["estimated_bytes"] == (
        estimate["host_samples"] * 62 * 1024 + (estimate["gpu_samples"] + 1) * 512
    )
    required = 2 * estimate["estimated_bytes"]
    assert resource_check(tmp_path, [], free=required)["disk_required_bytes"] == required
    with pytest.raises(ValueError, match="disk_space_insufficient"):
        resource_check(tmp_path, [], free=required - 1)
    longer = journal_estimate(fake_contract(), PLAN * 4)
    assert longer["estimated_bytes"] >= 4 * estimate["estimated_bytes"]


def test_disk_unreadable_refuses(tmp_path):
    def fail(path):
        raise OSError("fake volume unreadable")

    with pytest.raises(ValueError, match="disk_space_unreadable"):
        session_preflight(fake_contract(), tmp_path, PLAN, runner=process_runner([]), disk_usage=fail)


@pytest.mark.parametrize(
    "experiment,cmd,candidates,count",
    [
        ("L8", "run", 0, 3),
        ("L10", "run", 0, 4),
        ("L9-gross", "calibrate", 3, 2),
        ("L9-gross", "detect", 3, 5),
    ],
)
def test_session_resource_check_precedes_telemetry_and_any_request(
    tmp_path, monkeypatch, experiment, cmd, candidates, count
):
    calls = []

    def refuse(contract, root, plan, **kw):
        calls.append(plan)
        raise ValueError("closed_processes_running: Claude.exe")

    monkeypatch.setattr(perf_runners, "session_preflight", refuse)
    ctx = SimpleNamespace(
        fake=False,
        contract=fake_contract(),
        experiment=experiment,
        candidates=[{}] * candidates,
        args=SimpleNamespace(cmd=cmd, out_root=tmp_path),
    )
    with pytest.raises(perf_runners.Refuse, match="closed_processes_running"):
        perf_runners.Session(ctx, 1, ask=lambda prompt: pytest.fail("refusal before checklist or request"))
    assert len(calls) == 1 and len(calls[0]) == count
    if experiment == "L8":
        assert calls[0][-1]["prefill"] is True


@pytest.mark.parametrize("status", [None, 503, 200])
def test_existing_version_reachability_refuses_before_first_generation_or_passes(status):
    generated = []

    def wrapper(original):
        def handler(request):
            if request.url.path == "/api/version" and status != 200:
                if status is None:
                    raise httpx.ConnectError("FAKE server stopped", request=request)
                return httpx.Response(status)
            if request.url.path == "/api/generate":
                generated.append(request)
            return original(request)

        return handler

    capture, _ = virtual_run(handler=wrapper)
    if status == 200:
        assert generated and gate_result(capture)["decision"]["reasons"] == ["contract_unbound"]
    else:
        assert not generated and capture.infra
        assert gate_result(capture)["decision"]["exit_code"] == 2


def test_closed_process_file_is_hash_bound():
    manifest = build_manifest(ROOT, fake_contract(), experiment="L8", fake=True)
    path = "src/ledger/perf_closed_processes.json"
    assert path in manifest["files"]
    manifest["files"][path] = "0" * 64
    assert f"file hash differs: {path}" in verify_manifest(
        ROOT, manifest, fake_contract(), experiment="L8", fake=True
    )


def test_real_session_preflight_pass_uses_fake_process_and_disk_providers(tmp_path, monkeypatch):
    reviewed = json.loads(perf_preflight.CLOSED_PROCESSES.read_text(encoding="utf-8"))
    reviewed["status"] = "OWNER_REVIEWED"
    closed = tmp_path / "reviewed.json"
    closed.write_text(json.dumps(reviewed), encoding="utf-8", newline="\n")
    monkeypatch.setattr(perf_preflight, "CLOSED_PROCESSES", closed)
    monkeypatch.setattr(
        perf_runners,
        "session_ollama_check",
        lambda contract: perf_preflight.session_ollama_check(
            contract,
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"version": contract.ollama_version})
            ),
        ),
    )
    monkeypatch.setattr(perf_runners, "run_command", process_runner(["ollama", "ollama app"]))
    monkeypatch.setattr(perf_preflight.shutil, "disk_usage", lambda path: SimpleNamespace(free=10**12))
    answers = iter(["yes"] * 4 + ["declared mode", "no"])
    ctx = SimpleNamespace(
        fake=False,
        contract=fake_contract(),
        experiment="L10",
        args=SimpleNamespace(cmd="run", out_root=tmp_path),
    )
    session = perf_runners.Session(ctx, 1, ask=lambda prompt: next(answers))
    assert session.build_preflight["journal_estimate"]["planned_runs"] == 4
    assert session.checklist.confirmed and session.virtual is None
    assert session.started_utc is None


def test_preflight_refusal_has_existing_exit_code_and_one_clear_line(capsys):
    def refuse():
        raise perf_runners.Refuse("disk_space_insufficient: output volume requires 200 bytes")

    assert perf_runners._guarded(refuse) == 2
    assert capsys.readouterr().out.splitlines() == [
        "REFUSED (exit 2): disk_space_insufficient: output volume requires 200 bytes"
    ]
