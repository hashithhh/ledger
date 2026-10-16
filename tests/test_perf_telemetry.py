"""CORRECTNESS ONLY: owner CSV/conditions and fake process runners, never GPU queries."""

import json
import subprocess
from pathlib import Path

import pytest

from ledger.perf_contract import GuardParameters, PerfContract
from ledger.perf_gate import InvalidMeasurement
from ledger.perf_telemetry import (
    NvidiaSampler,
    capture_conditions,
    parse_conditions,
    parse_gpu_csv,
    parse_nvidia_version,
)

FIXTURES = Path(__file__).parent / "fixtures" / "perf" / "owner-20261016"


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_exact_recorded_csv_skips_all_six_repeated_headers_and_preserves_units_and_raw():
    rows = parse_gpu_csv(fixture("nvidia-smi-query.csv"))
    assert len(rows) == 6
    assert [r.pstate for r in rows] == ["P0", "P0", "P0", "P4", "P5", "P8"]
    assert rows[0].sm_clock_mhz == 2685 and rows[0].memory_clock_mhz == 8201
    assert rows[0].power_draw_w == 68.53 and rows[0].throttle_bits == 4
    assert rows[-1].memory_used_mib == 5715 and rows[-1].memory_total_mib == 6141
    assert rows[0].raw["clocks.current.sm [MHz]"] == "2685 MHz"
    assert rows[0].source_timestamp == "2026/10/16 23:57:14.882"
    assert rows[0].utilization_pct is None  # Not present in this fixture; never impute idle.
    assert PerfContract().loaded_memory_interval is None


@pytest.mark.parametrize(
    "field,old",
    [
        ("pstate", "P0"),
        ("sm_clock_mhz", "2685 MHz"),
        ("memory_clock_mhz", "8201 MHz"),
        ("temperature_c", ", 43,"),
        ("memory_used_mib", "5715 MiB"),
        ("throttle_bits", "0x0000000000000004"),
    ],
)
def test_unavailable_required_columns_are_retained_as_unreadable_not_zero(field, old):
    raw = fixture("nvidia-smi-query.csv")
    replacement = ", N/A," if old.startswith(",") else "[N/A]"
    row = parse_gpu_csv(raw.replace(old, replacement, 1))[0]
    assert getattr(row, field) is None and row.issues


def test_power_draw_is_record_only_even_when_unavailable_or_unparseable():
    for value in ("N/A", "[N/A]", "not-readable"):
        row = parse_gpu_csv(fixture("nvidia-smi-query.csv").replace("68.53 W", value))[0]
        assert row.power_draw_w is None and not row.issues


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "timestamp,pstate\n",
        "not a header\n",
        fixture("nvidia-smi-query.csv").replace("2685 MHz,", "2685 MHz, unexpected,", 1),
    ],
)
def test_malformed_or_changed_csv_shape_is_not_silently_reinterpreted(raw):
    with pytest.raises(InvalidMeasurement):
        parse_gpu_csv(raw)


def test_nvidia_version_fixture_is_read_without_claiming_a_configured_power_limit():
    versions = parse_nvidia_version(fixture("nvidia-smi-version.txt"))
    assert versions == {"nvidia_smi": "595.97", "nvml": "595.97", "driver": "595.97", "cuda": "13.2"}


def test_conditions_fixture_keeps_boot_and_process_starts_record_only():
    result = parse_conditions(fixture("conditions.json"))
    assert result["boot_time"] == "2026-10-16T01:05:39.5000000+05:30"
    assert len(result["ollama_processes"]) == 2 and result["ollama_processes"][0]["id"] == 90288
    assert result["free_ram_gib"] == 0.47 and result["battery_status"] == 2
    assert "ac_online" not in result  # Battery status is preserved, not invented into an AC sample.


def test_missing_record_only_process_start_or_boot_does_not_change_validity():
    raw = json.loads(fixture("conditions.json"))
    raw.pop("boot_time")
    raw["ollama_processes"][0].pop("start")
    parsed = parse_conditions(json.dumps(raw))
    assert parsed["boot_time"] is None and parsed["ollama_processes"][0]["start"] is None


def test_sampler_uses_injected_process_and_monotonic_receipt_times_not_csv_wall_time():
    times, calls = iter((10.0, 10.2, 11.0, 11.2)), []
    one_sample = "\n".join(fixture("nvidia-smi-query.csv").splitlines()[:2])

    def run(argv, *, timeout):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, one_sample, "")

    sampler = NvidiaSampler(GuardParameters(), runner=run, clock=lambda: next(times))
    first, second = sampler.sample(), sampler.sample()
    assert first.sample.timestamp == 10.2 and second.sample.timestamp == 11.2
    assert first.query_started_at == 10 and first.source_timestamp.startswith("2026/")
    assert calls[0][0] == "nvidia-smi" and "--format=csv" in calls[0]
    assert first.sample.utilization_pct is None and first.sample.memory_used_mib == 5715


def test_sampling_gaps_reuse_registered_core_rule_including_boundaries():
    clock = iter((0, 0.25, 2, 2.25))
    one_sample = "\n".join(fixture("nvidia-smi-query.csv").splitlines()[:2])
    sampler = NvidiaSampler(
        GuardParameters(),
        clock=lambda: next(clock),
        runner=lambda argv, **kw: subprocess.CompletedProcess(argv, 0, one_sample, ""),
    )
    sampler.sample()
    sampler.sample()
    assert "delayed_gap_budget_exceeded" in sampler.coverage(0, 3)


@pytest.mark.parametrize("failure", ["exit", "timeout", "missing", "multiple"])
def test_failed_process_or_ambiguous_multirow_sample_never_reuses_an_old_reading(failure):
    def run(argv, *, timeout):
        if failure == "timeout":
            raise subprocess.TimeoutExpired(argv, timeout)
        if failure == "missing":
            raise FileNotFoundError("FAKE")
        return subprocess.CompletedProcess(
            argv, 1 if failure == "exit" else 0, fixture("nvidia-smi-query.csv"), "FAKE"
        )

    sampler = NvidiaSampler(GuardParameters(), runner=run, clock=lambda: 10)
    captured = sampler.sample()
    assert captured.error and captured.sample is None and captured.exit_code == 2


def test_missing_gpu_utilization_is_explicitly_unreadable_not_a_valid_full_guard_sample():
    raw = "\n".join(fixture("nvidia-smi-query.csv").splitlines()[:2])
    sampler = NvidiaSampler(
        GuardParameters(),
        clock=lambda: 10,
        runner=lambda argv, **kw: subprocess.CompletedProcess(argv, 0, raw, ""),
    )
    result = sampler.sample()
    assert result.exit_code == 2 and result.sample.utilization_pct is None


def test_synthetic_extra_utilization_column_is_supported_without_claiming_fixture_verification():
    # This is deliberately NOT an owner-captured runtime fixture.
    header, row = fixture("nvidia-smi-query.csv").splitlines()[:2]
    raw = header + ", utilization.gpu [%]\n" + row + ", 50 %\n"
    sampler = NvidiaSampler(
        GuardParameters(),
        clock=lambda: 10,
        runner=lambda argv, **kw: subprocess.CompletedProcess(argv, 0, raw, ""),
    )
    result = sampler.sample()
    assert result.error is None and result.sample.utilization_pct == 50


def test_conditions_capture_uses_only_fake_runner_and_preserves_record_only_extras(tmp_path):
    from ledger.perf_collector import JsonlJournal

    path = tmp_path / "conditions.jsonl"
    calls = []

    def run(argv, *, timeout):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, fixture("conditions.json"), "")

    result = capture_conditions(runner=run, clock=lambda: 10, journal=JsonlJournal(path))
    assert result.error is None and result.conditions["ollama_processes"][0]["start"]
    assert calls[0][:3] == ("powershell.exe", "-NoProfile", "-NonInteractive")
    assert json.loads(path.read_text())["conditions"]["boot_time"]


def test_sampler_iteration_waits_for_nominal_cadence_without_backfilling_timestamps():
    now, sleeps = [0.0], []
    header, row = fixture("nvidia-smi-query.csv").splitlines()[:2]
    raw = header + ", utilization.gpu [%]\n" + row + ", 50 %\n"

    def run(argv, **kw):
        now[0] += 0.1  # SYNTHETIC process cost, no actual process.
        return subprocess.CompletedProcess(argv, 0, raw, "")

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    sampler = NvidiaSampler(GuardParameters(), clock=lambda: now[0], runner=run)
    captures = list(sampler.iter_samples(lambda: len(sampler.captures) == 3, sleep=sleep))
    assert [c.sample.timestamp for c in captures] == pytest.approx([0.1, 0.35, 0.6])
    assert sleeps == pytest.approx([0.15, 0.15])
