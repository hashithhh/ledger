"""CORRECTNESS ONLY: the whole Linux path through the real protocol and gate on the dry-run fake
(Run 9 5B item 10). FAKE pins, virtual clock, nothing real; never evidence."""

from dataclasses import replace
from datetime import datetime

import pytest

from ledger.perf_contract import MemoryInterval, Residency
from ledger.perf_fake import ZONE, Scenario, VirtualEnv, fake_contract
from ledger.perf_preflight import fake_checklist
from ledger.perf_protocol import gate_result, run_once

STORE = (("ledger-judge-qwen3-4b-8k:latest", "f" * 64),)


def linux_run(scenario=None, *, baseline=None, attempts=3):
    scenario = Scenario() if scenario is None else scenario
    contract = fake_contract(linux=True)
    if baseline is not None:
        contract = replace(
            contract,
            baseline_decode_tps=baseline,
            expected_residency=Residency(
                "ollama-ps-text/v2:100% GPU;runner=llamacpp", "ollama-ps-text/v2:3.9 GB"
            ),
            loaded_memory_interval=MemoryInterval(4400, 4400),
            binding_reference="FAKE correctness-only binding",
            model_store_pins=STORE,
        )
    start = datetime(2026, 11, 21, tzinfo=ZONE)
    virtual = VirtualEnv(contract, scenario, utc_start=start, boot_time=start)
    env = virtual.environment(contract, fake_checklist(contract, rebooted=True), None)
    capture = run_once(env, attempts=attempts)
    return capture, gate_result(capture)


def test_the_fake_linux_contract_is_the_linux_shape_with_fake_pins():
    contract = fake_contract(linux=True)
    assert contract.platform == "linux" and contract.power_scheme_guid is None
    assert contract.executable_pins_sha256 and contract.server_settings_sha256
    assert contract.process_allowlist == ("FAKE-desktop",) and not contract.bound
    assert fake_contract().platform == "windows"  # The Windows dry run is unchanged.


@pytest.mark.parametrize("baseline,exit_code", [(60, 0), (70, 1)])
def test_a_clean_bound_linux_dry_run_passes_or_regresses_on_rate_alone(baseline, exit_code):
    capture, result = linux_run(baseline=baseline)
    assert capture.infra == [] and capture.preflight == []
    assert result["decision"]["exit_code"] == exit_code, result["decision"]
    guards = result["analysis"]["guard_results"]
    for name in ("sw_thermal_in_decode", "enforced_power_limit", "nvidia_powerd", "gpu_processes"):
        assert guards["checks"][name]["passed"] is True, name
    assert guards["sw_thermal_outside_decode"]["count"] == 0
    evidence = capture.evidence
    assert {p.command for p in evidence.processes} == {"FAKE-desktop", "llama-server"}
    assert all(p.is_ollama is (p.command == "llama-server") for p in evidence.processes)
    assert {h.nvidia_powerd_state for h in evidence.host} == {"inactive"}
    assert {g.enforced_power_limit_w for g in evidence.gpu} == {60.0}
    assert capture.meta["conditions"]["parsed"]["kernel_release"] == "7.0.0-43-generic"


def test_an_unbound_linux_dry_run_is_exit_2_contract_unbound_only():
    _, result = linux_run()
    assert result["decision"]["exit_code"] == 2 and result["decision"]["reasons"] == ["contract_unbound"]


@pytest.mark.parametrize(
    "scenario,reason",
    [
        (Scenario(powerd_active_at=3), "nvidia_powerd_changed"),
        (Scenario(power_limit_w_at=(3, 64.03)), "enforced_power_limit_changed"),
        (Scenario(foreign_process_at=3), "unexpected_gpu_process"),
        (Scenario(foreign_process_at=3), "competing_gpu_load"),
        (Scenario(foreign_process_at=3, foreign_busy=False), "unexpected_gpu_process"),
        (Scenario(ac_offline_at=3), "ac_offline"),
    ],
)
def test_each_linux_fault_mid_run_is_exit_2_for_its_own_reason(scenario, reason):
    _, result = linux_run(scenario, baseline=60)
    assert result["decision"]["exit_code"] == 2 and reason in result["decision"]["reasons"], result[
        "decision"
    ]


def test_a_foreign_process_also_fails_the_end_of_run_compute_apps_reading():
    capture, result = linux_run(Scenario(foreign_process_at=3), baseline=60)
    assert "compute_apps_unexpected" in capture.infra
    assert "compute_apps_unexpected" in result["decision"]["reasons"]


def test_an_active_powerd_refuses_at_preflight_before_any_request():
    capture, result = linux_run(Scenario(powerd_active_at=0), baseline=60)
    assert result["decision"]["exit_code"] == 2 and capture.requests == []
    assert "nvidia_powerd_changed" in {f["code"] for f in capture.preflight}


def test_a_changed_executable_pin_refuses_at_preflight():
    contract = replace(fake_contract(linux=True), executable_pins_sha256="0" * 64)
    start = datetime(2026, 11, 21, tzinfo=ZONE)
    virtual = VirtualEnv(contract, Scenario(), utc_start=start, boot_time=start)
    capture = run_once(virtual.environment(contract, fake_checklist(contract, rebooted=True), None))
    assert capture.requests == [] and "executable_pins_changed" in {f["code"] for f in capture.preflight}


def _rehearse(tmp_path, monkeypatch, *extra):
    import json

    from ledger import perf_runners

    monkeypatch.setattr(perf_runners, "SCRATCH", tmp_path)
    script = perf_runners.ROOT / "scripts/perf/setup.py"
    code = perf_runners.main_setup(
        ["rehearse", "--out-root", str(tmp_path), "--dry-run", "--short", *extra], script=script
    )
    reports = [json.loads(p.read_text()) for p in tmp_path.glob("rehearsal-*/rehearsal.json")]
    return code, reports


def test_the_o6_rehearsal_shows_pmon_detection_of_a_foreign_workload(tmp_path, monkeypatch):
    code, (report,) = _rehearse(tmp_path, monkeypatch, "--foreign-workload", "2")
    o6 = report["o6"]
    assert code == 2 and report["verdict"] == "INCOMPLETE_NOT_EVIDENCE"  # Expected to end exit 2 (A5 4.9).
    assert o6["shown"] is True and o6["exit_code"] == 2
    assert {"unexpected_gpu_process", "competing_gpu_load"} <= set(o6["rules_fired"])
    assert o6["foreign_commands"] == ["FAKE-foreign-cuda"] and o6["foreign_rows_during_a_scored_request"] > 0
    assert o6["foreign_numeric_sm_rows"] > 0
    assert report["label"].startswith("FAKE") and report["rehearsal"] is True


def test_a_plain_linux_rehearsal_has_no_o6_section_and_completes(tmp_path, monkeypatch):
    code, (report,) = _rehearse(tmp_path, monkeypatch)
    assert code == 0 and "o6" not in report and report["verdict"] == "COMPLETED_NOT_EVIDENCE"
    assert set(report["telemetry"]) == {"gpu", "host", "residency", "processes"}


def test_the_o6_option_is_linux_only_and_never_runs_outside_a_rehearsal(tmp_path, monkeypatch):
    from ledger import perf_rehearsal

    monkeypatch.setattr(perf_rehearsal, "registered_platform", lambda: "windows")
    code, reports = _rehearse(tmp_path, monkeypatch, "--foreign-workload", "2")
    assert code == 2 and reports == []
    contract = fake_contract(linux=True)
    start = datetime(2026, 11, 21, tzinfo=ZONE)
    virtual = VirtualEnv(contract, Scenario(), utc_start=start, boot_time=start)
    env = virtual.environment(contract, fake_checklist(contract, rebooted=True), None)
    env.before_scored = lambda index: None
    assert "before_scored_outside_rehearsal" in run_once(env).infra
