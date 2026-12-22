"""Host smoke correctness only: virtual time and a Python child, never real host telemetry."""

import json
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ledger.api.deps import require_identity
from ledger.api.performance import router
from ledger.auth import Identity
from ledger.perf_contract import GuardParameters
from ledger.perf_loop import LoopReader, _popen, host_loop_argv, parse_host_line, run_host_smoke
from ledger.perf_runners import ROOT, main_setup

ROW = {
    "captured_at": "2026-10-19T10:00:00+05:30",
    "ac_online": True,
    "power_scheme_guid": "7d643745-3b0c-497d-b3cc-c8720ea1d3f9",
    "power_settings_sha256": "a" * 64,
    "free_ram_gib": 4.0,
    "process_identities": [],
    "engines": [],
    "counters_readable": True,
    "cpu_utilization_pct": 5.0,
    "error": None,
}
SCRIPT = ROOT / "scripts/perf/setup.py"


def virtual_host(deliveries, *, row=None, failure=None):
    now = [0.0]
    rules = GuardParameters()
    reader = LoopReader(
        "host",
        host_loop_argv("classification-only.exe"),
        parse_host_line,
        max_gap_s=rules.max_host_gap_s,
        startup_s=15,
        clock=lambda: now[0],
    )
    pending = list(deliveries)

    def sleep(dt):
        end = now[0] + dt
        while pending and pending[0] <= end:
            now[0] = pending.pop(0)
            reader.feed(json.dumps(ROW if row is None else row), now[0])
        if failure and end >= 2:
            reader._fail(failure)
        now[0] = end

    return run_host_smoke(
        20,
        rules,
        ollama_exe="classification-only.exe",
        reader=reader,
        spawn=False,
        clock=lambda: now[0],
        sleep=sleep,
    )


def test_host_smoke_steady_loop_and_registered_gap():
    report = virtual_host(list(range(1, 21)))
    assert report["samples"] == 20 and report["max_receipt_gap_s"] == 1
    assert report["registered_max_gap_s"] == 3 and report["failure"] is None
    assert report["verdict"] == "OK" and report["exit_code"] == 0


def test_host_smoke_exact_three_second_gap_passes():
    report = virtual_host(list(range(1, 21, 3)))
    assert report["max_receipt_gap_s"] == 3 and report["exit_code"] == 0


@pytest.mark.parametrize(
    "deliveries",
    [
        list(range(1, 6)),
        [1, 2, 6, *range(7, 21)],
        [1, 2, 5.01, *range(6, 21)],
    ],
)
def test_host_smoke_tail_and_recovered_stalls_are_exit_2(deliveries):
    report = virtual_host(deliveries)
    assert report["failure"] == "host_stalled" and report["verdict"] == "STALL"
    assert report["exit_code"] == 2


def test_host_smoke_silence_is_exit_2():
    report = virtual_host([])
    assert report["verdict"] == "SILENT" and report["failure"] == "host_silent"
    assert report["exit_code"] == 2


@pytest.mark.parametrize("failure", ["exited", "start_failed", "unreadable"])
def test_host_smoke_latched_failures_are_exit_2(failure):
    report = virtual_host([1, 2], failure=failure)
    assert report["failure"] == f"host_{failure}" and report["verdict"] == "FAILED"
    assert report["exit_code"] == 2


@pytest.mark.parametrize(
    "change",
    [
        {"error": "SYNTHETIC counter failure"},
        {"counters_readable": False},
        {"ac_online": None},
        {"power_scheme_guid": None},
        {"power_settings_sha256": None},
        {"free_ram_gib": None},
        {"cpu_utilization_pct": None},
    ],
)
def test_host_smoke_unreadable_channels_cannot_pass(change):
    report = virtual_host(list(range(1, 21)), row=ROW | change)
    assert report["unreadable_samples"] == 20 and report["failure"] == "host_channels_unreadable"
    assert report["verdict"] == "FAILED" and report["exit_code"] == 2


def test_host_smoke_command_uses_only_host_process_and_api_refuses_output(tmp_path, monkeypatch, capsys):
    from ledger import perf_runners

    monkeypatch.setattr(perf_runners, "registered_platform", lambda: "windows")  # The PowerShell sampler.
    monkeypatch.setattr(perf_runners, "SCRATCH", tmp_path)
    spawned = []

    def popen(argv):
        spawned.append(argv)
        child = (
            "import time\n"
            "for _ in range(100):\n"
            f"    print({json.dumps(ROW)!r}, flush=True)\n"
            "    time.sleep(0.1)\n"
        )
        return _popen((sys.executable, "-c", child))

    code = main_setup(
        [
            "host-smoke",
            "--seconds",
            "2",
            "--out-root",
            str(tmp_path),
            "--ollama-exe",
            "classification-only.exe",
        ],
        script=SCRIPT,
        popen=popen,
    )
    assert code == 0 and spawned == [host_loop_argv("classification-only.exe")]
    out = capsys.readouterr().out
    assert "registered maximum 3.0 s" in out and "verdict: OK (exit 0)" in out
    document = json.loads(next(tmp_path.glob("host-smoke-*/host-smoke.json")).read_text())
    assert document["fake"] is True and "FAKE" in document["label"] and "NOT EVIDENCE" in document["label"]
    assert document["report"]["samples"] >= 2 and "evidence" not in document and "record" not in document
    # Actual route validation, authentication overridden; no database or endpoint body is reached.
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_identity] = lambda: Identity(1, 1, "perf", "tester", False)
    with TestClient(app) as client:
        assert client.post("/v1/perf/records", json=document).status_code == 422


def test_host_smoke_refuses_outside_scratchpad_before_spawning(tmp_path, capsys):
    def forbidden(argv):
        pytest.fail("must refuse before spawning")

    assert (
        main_setup(
            [
                "host-smoke",
                "--out-root",
                str(tmp_path),
            ],
            script=SCRIPT,
            popen=forbidden,
        )
        == 2
    )
    assert "smoke output goes only under" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("seconds", ["0", "-1", "nan", "inf"])
def test_host_smoke_refuses_invalid_duration(seconds, capsys):
    assert main_setup(["host-smoke", "--seconds", seconds], script=SCRIPT) == 2
    assert "seconds must be finite and positive" in capsys.readouterr().out
