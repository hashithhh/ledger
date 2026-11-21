"""CORRECTNESS ONLY: Amendment 5 4.12 (reason mask, O1) and 4.10 (settle rule, O2) on the Linux
probe recordings. No sampler, nvidia-smi or Ollama call; the owner's files are read as text.

Probe arms (section 2.4): arm 1 `loaded-20261111T210500` ran with `nvidia-powerd` active, arm 2
`loaded-20261111T212811` with it stopped. Both are EXPLORATORY, NOT EVIDENCE.
"""

import csv
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from ledger.perf_collector import parse_ollama_ps
from ledger.perf_contract import PerfContract, Residency
from ledger.perf_gate import (
    LINUX_REASON_MASK,
    SW_THERMAL_SLOWDOWN_BIT,
    DecodeRecord,
    GpuSample,
    HostSample,
    InvalidMeasurement,
    _gpu_issues,
    sw_thermal_outside_decode,
)
from ledger.perf_preflight import Checklist, preflight_conditions
from ledger.perf_protocol import preload_settled
from ledger.perf_telemetry import (
    LINUX_GPU_HEADERS,
    PMON_HEADER,
    PMON_UNITS,
    parse_gpu_csv,
    parse_pmon,
    pmon_by_pid,
)

FIXTURES = Path(__file__).parent / "fixtures" / "perf" / "linux-20261111"
ARM1, ARM2 = FIXTURES / "loaded-20261111T210500", FIXTURES / "loaded-20261111T212811"
PMON_HEADER_TEXT = " ".join(PMON_HEADER) + "\n" + " ".join(PMON_UNITS) + "\n"
IST = timezone(timedelta(hours=5, minutes=30))  # nvidia-smi wrote local time; requests.csv is epoch.


def gpu_samples(arm: Path) -> list[GpuSample]:
    """The recorded CSV through the production parser (Linux layout, perf_telemetry.parse_gpu_csv)."""
    readings = parse_gpu_csv((arm / "gpu.csv").read_text(encoding="utf-8"))
    samples = []
    for r in readings:
        assert r.issues == (), r.issues
        stamp = datetime.strptime(r.source_timestamp, "%Y/%m/%d %H:%M:%S.%f").replace(tzinfo=IST)
        samples.append(
            GpuSample(
                stamp.timestamp(),
                r.pstate,
                r.sm_clock_mhz,
                r.memory_clock_mhz,
                r.temperature_c,
                r.throttle_bits,
                r.utilization_pct,
                r.memory_used_mib,
                r.power_draw_w,
                r.enforced_power_limit_w,
            )
        )
    return samples


def requests(arm: Path) -> tuple[DecodeRecord, ...]:
    """Warm-up and block requests (not `cold`); no decode marks, so the 1 s-edge fallback applies."""
    records = []
    for name, started, ended, _ in csv.reader(
        (arm / "requests.csv").read_text(encoding="utf-8").splitlines()
    ):
        if name != "cold":
            records.append(DecodeRecord(name, 1, 1, float(started), float(ended), phase="warmup"))
    return tuple(records)


def phases(arm: Path) -> dict[str, float]:
    lines = (arm / "phases.csv").read_text(encoding="utf-8").splitlines()
    return {name: float(t) for name, t in csv.reader(lines)}


def evidence(arm: Path, gpu=None) -> SimpleNamespace:
    marks = phases(arm)
    cold = next(csv.reader((arm / "requests.csv").read_text(encoding="utf-8").splitlines()))
    return SimpleNamespace(
        gpu=tuple(gpu_samples(arm) if gpu is None else gpu),
        load_started_at=marks["cold"],
        cold_completed_at=float(cold[2]),
    )


def thermal_requests(arm: Path) -> list[str]:
    """Requests whose decode window (1 s edges excluded) holds a sample with bit 0x20."""
    hot = [s.timestamp for s in gpu_samples(arm) if s.throttle_bits & SW_THERMAL_SLOWDOWN_BIT]
    return [r.prompt_id for r in requests(arm) if any(r.started_at + 1 <= t <= r.ended_at - 1 for t in hot)]


# 4.12 reason mask -----------------------------------------------------------------------
def test_recordings_have_the_request_counts_the_amendment_cites():
    assert len(requests(ARM1)) == 92 and len(requests(ARM2)) == 91


def test_arm2_passes_the_linux_gpu_guards_and_its_0x20_samples_are_reported_only():
    contract = PerfContract()
    assert _gpu_issues(contract, evidence(ARM2), requests(ARM2)) == []
    assert thermal_requests(ARM2) == []
    report = sw_thermal_outside_decode(contract, evidence(ARM2), requests(ARM2))
    assert report["count"] == 82  # Amendment 5 4.12: 82 samples with 0x24 in arm 2, none in decode.
    assert set(report["phases"]) <= {"cold", "request_edge", "between_requests", "after_scoring"}
    assert report["temperature_min_c"] <= report["temperature_max_c"] < 70


def test_arm1_is_invalid_for_sw_thermal_slowdown_inside_14_decode_windows():
    issues = _gpu_issues(PerfContract(), evidence(ARM1), requests(ARM1))
    assert "sw_thermal_slowdown_in_decode" in issues
    assert "unexpected_throttle_bits" not in issues  # Rule 1 holds: no bit outside 0x25.
    hot = thermal_requests(ARM1)
    assert len(hot) == 14, hot  # Amendment 5 4.12 rule 2: "arm 1 fails it in 14 of 92 requests".
    hot_samples = [
        s
        for s in gpu_samples(ARM1)
        if s.throttle_bits & SW_THERMAL_SLOWDOWN_BIT
        and any(r.started_at + 1 <= s.timestamp <= r.ended_at - 1 for r in requests(ARM1))
    ]
    assert {s.throttle_bits for s in hot_samples} == {0x24}


def test_the_windows_rule_is_unchanged_and_would_refuse_every_linux_run():
    issues = _gpu_issues(PerfContract.windows(), evidence(ARM2), requests(ARM2))
    assert "unexpected_throttle_bits" in issues


@pytest.mark.parametrize("bit", [0x2, 0x8, 0x10, 0x40, 0x80, 0x100])
def test_any_bit_outside_0x25_invalidates_anywhere_on_linux(bit):
    assert not bit & LINUX_REASON_MASK
    samples = gpu_samples(ARM2)
    idle = next(i for i, s in enumerate(samples) if s.timestamp > phases(ARM2)["end"] - 10)
    samples[idle] = replace(samples[idle], throttle_bits=samples[idle].throttle_bits | bit)
    issues = _gpu_issues(PerfContract(), evidence(ARM2, samples), requests(ARM2))
    assert "unexpected_throttle_bits" in issues


def test_0x20_outside_a_decode_window_but_inside_the_request_edge_does_not_invalidate():
    samples, reqs = gpu_samples(ARM2), requests(ARM2)
    first = reqs[0]
    edge = next(i for i, s in enumerate(samples) if first.started_at <= s.timestamp < first.started_at + 1)
    samples[edge] = replace(samples[edge], throttle_bits=0x24)
    contract = PerfContract()
    assert _gpu_issues(contract, evidence(ARM2, samples), reqs) == []
    assert sw_thermal_outside_decode(contract, evidence(ARM2, samples), reqs)["phases"]["request_edge"] >= 1
    inside = next(
        i for i, s in enumerate(samples) if first.started_at + 2 <= s.timestamp <= first.ended_at - 2
    )
    samples[inside] = replace(samples[inside], throttle_bits=0x24)
    assert _gpu_issues(contract, evidence(ARM2, samples), reqs) == ["sw_thermal_slowdown_in_decode"]


def test_windows_contract_has_no_rule_3_report():
    assert sw_thermal_outside_decode(PerfContract.windows(), evidence(ARM2), requests(ARM2)) is None


# 4.10 settle rule -----------------------------------------------------------------------
def _first_settled(samples, absent_at, rules):
    for n in range(1, len(samples) + 1):
        if preload_settled(samples[:n], absent_at, rules):
            return samples[n - 1]
    return None


def test_arm1_post_unload_transient_settles_only_after_two_clean_seconds():
    rules, unload = PerfContract().guards, phases(ARM1)["unload"]
    after = [s for s in gpu_samples(ARM1) if s.timestamp > unload]
    assert [s.memory_used_mib for s in after[:5]] == [12, 12, 102, 102, 12]  # gpu.csv:2725-2729
    last_spike = after[3].timestamp
    settled = _first_settled(after, unload, rules)
    assert settled is not None and settled.timestamp - after[4].timestamp >= 2.0
    assert settled.timestamp > last_spike + 2.0
    # The registered (pre-Amendment-5) rule would have settled on the first 12 MiB sample, before
    # the two 102 MiB samples: that is the refusal the amendment removes.
    old = _first_settled(after, unload, replace(rules, preload_settle_s=0.0))
    assert old is after[0]


def test_arm2_flat_floor_settles_at_two_seconds():
    rules, unload = PerfContract().guards, phases(ARM2)["unload"]
    after = [s for s in gpu_samples(ARM2) if s.timestamp > unload]
    assert {s.memory_used_mib for s in after[:40]} == {12}
    settled = _first_settled(after, unload, rules)
    assert settled.timestamp - after[0].timestamp >= 2.0
    assert after[after.index(settled) - 1].timestamp - after[0].timestamp < 2.0


def _flat(values, start=100.0, period=0.25):
    return [GpuSample(start + i * period, "P8", 210, 405, 36, 1, 0, value) for i, value in enumerate(values)]


def test_settle_ignores_samples_before_absence_and_restarts_on_unreadable_or_gap():
    rules = PerfContract().guards
    assert not preload_settled(_flat([12] * 20), 200.0, rules)  # Nothing fresh.
    assert preload_settled(_flat([3820] * 4 + [12] * 9), 100.5, rules)  # Pre-absence samples ignored.
    assert not preload_settled(_flat([12] * 8 + [None] + [12] * 8), 99.0, rules)
    gapped = _flat([12] * 5) + _flat([12] * 5, start=103.5)
    assert not preload_settled(gapped, 99.0, rules)  # 2.5 s gap > max_gpu_gap_s restarts the span.
    assert preload_settled(_flat([64] * 9), 99.0, rules) and not preload_settled(_flat([65] * 9), 99.0, rules)


def test_windows_settle_is_the_old_first_fresh_sample_rule():
    rules = PerfContract.windows().guards
    assert preload_settled(_flat([3820, 400]), 100.1, rules)
    assert not preload_settled(_flat([400, 399]), 99.0, rules)


# 4.5 rule 3 (O5) enforced power limit ---------------------------------------------------
def test_the_probe_csv_header_is_the_registered_linux_layout():
    header = (ARM2 / "gpu.csv").read_text(encoding="utf-8").splitlines()[0]
    assert tuple(c.strip() for c in header.split(",")) == LINUX_GPU_HEADERS


def test_arm2_holds_60_w_in_every_sample_and_arm1_does_not():
    assert {s.enforced_power_limit_w for s in gpu_samples(ARM2)} == {60.0}
    arm1 = {s.enforced_power_limit_w for s in gpu_samples(ARM1)}
    assert 60.0 in arm1 and len(arm1) > 1  # nvidia-powerd active: 64.03 W, 65.08 W (gpu.csv:2720-2732)
    assert "enforced_power_limit_changed" in _gpu_issues(PerfContract(), evidence(ARM1), requests(ARM1))


@pytest.mark.parametrize(
    "value,issue", [(60.01, "enforced_power_limit_changed"), (None, "gpu_telemetry_unreadable")]
)
def test_one_off_limit_sample_invalidates_the_linux_run(value, issue):
    samples = gpu_samples(ARM2)
    samples[len(samples) // 2] = replace(samples[len(samples) // 2], enforced_power_limit_w=value)
    assert issue in _gpu_issues(PerfContract(), evidence(ARM2, samples), requests(ARM2))


def test_windows_contract_ignores_the_missing_limit_channel():
    samples = [
        replace(s, enforced_power_limit_w=None, throttle_bits=s.throttle_bits & 0x5)
        for s in gpu_samples(ARM2)
    ]
    assert "gpu_telemetry_unreadable" not in _gpu_issues(
        PerfContract.windows(), evidence(ARM2, samples), requests(ARM2)
    )


@pytest.mark.parametrize(
    "value,refused", [(60.0, False), (60.004, False), (59.99, True), (65.08, True), (None, True)]
)
def test_preflight_refuses_any_enforced_limit_but_60_w_on_linux(value, refused):
    gpu = replace(gpu_samples(ARM2)[0], enforced_power_limit_w=value)
    failures = preflight_conditions(PerfContract(), None, gpu, Checklist(True, None, None, ()))
    assert ("enforced_power_limit_changed" in {f.code for f in failures}) is refused
    windows = preflight_conditions(PerfContract.windows(), None, gpu, Checklist(True, None, None, ()))
    assert "enforced_power_limit_changed" not in {f.code for f in windows}


# Section 9 item 13: `ollama ps` on 0.40.16 ----------------------------------------------
PROBE = Path(__file__).resolve().parents[1] / "docs" / "results" / "evidence" / "linux-probe-20261111"


@pytest.mark.parametrize("arm", ["loaded-20261111T210500", "loaded-20261111T212811"])
@pytest.mark.parametrize(
    "name", ["ollama-ps-1-loaded.txt", "ollama-ps-2-after-load.txt", "ollama-ps-3-after-idle.txt"]
)
def test_the_seven_column_linux_layout_parses_and_pins_the_runner(arm, name):
    parsed = parse_ollama_ps((PROBE / arm / name).read_bytes(), PerfContract())
    assert parsed.residency == Residency(
        "ollama-ps-text/v2:100% GPU;runner=llamacpp", "ollama-ps-text/v2:3.9 GB"
    )
    assert parsed.raw_fields["RUNNER"] == "llamacpp" and parsed.raw_fields["ID"] == "814d45e79cc7"


@pytest.mark.parametrize(
    "name", ["ollama-ps-0-preload.txt", "ollama-ps-4-unloaded.txt", "ollama-ps-5-end.txt"]
)
def test_header_only_linux_output_is_absence(name):
    raw = (PROBE / "loaded-20261111T212811" / name).read_bytes()
    assert parse_ollama_ps(raw, PerfContract(), require_loaded=False) is None


def test_each_platform_refuses_the_other_layout_and_a_changed_runner():
    linux = (PROBE / "loaded-20261111T212811" / "ollama-ps-1-loaded.txt").read_text(encoding="utf-8")
    windows = (Path(__file__).parent / "fixtures" / "perf" / "owner-20261016" / "ollama-ps.txt").read_bytes()
    with pytest.raises(InvalidMeasurement, match="ps_text_unreadable"):
        parse_ollama_ps(linux, PerfContract.windows())
    with pytest.raises(InvalidMeasurement, match="ps_text_unreadable"):
        parse_ollama_ps(windows, PerfContract())
    with pytest.raises(InvalidMeasurement, match="ps_runner_changed"):
        parse_ollama_ps(linux.replace("llamacpp   ", "ollama     "), PerfContract())
    assert (
        parse_ollama_ps(windows, PerfContract.windows()).residency.processor_split
        == "ollama-ps-text/v1:100% GPU"
    )


# Section 9 item 18: pmon parser ---------------------------------------------------------
@pytest.mark.parametrize("arm", ["loaded-20261111T210500", "loaded-20261111T212811"])
def test_pmon_recordings_parse_with_repeated_headers_and_dashes(arm):
    text = (PROBE / arm / "pmon.txt").read_text(encoding="utf-8")
    rows = parse_pmon(text)
    data_lines = [line for line in text.splitlines() if line.strip() and not line.startswith("#")]
    assert len(rows) == len(data_lines) and sum(line.startswith("#") for line in text.splitlines()) > 2
    by_pid = pmon_by_pid(rows)
    commands = {pid: {r.command for r in found} for pid, found in by_pid.items()}
    assert all(len(names) == 1 for names in commands.values())
    names = set().union(*commands.values())
    assert names == {"gnome-shell", "llama-server"}  # Amendment 5 4.9: the observed set, both arms.
    shell = next(found for found in by_pid.values() if found[0].command == "gnome-shell")
    assert {r.type for r in shell} == {"G"} and all(r.metrics["sm"] is None for r in shell)  # `-`, not 0.
    server = [r for found in by_pid.values() for r in found if r.command == "llama-server"]
    assert {r.type for r in server} == {"C"}


def _pmon_row(kind="G", sm="-", metrics=8):
    return " ".join(["20261111", "21:28:12", "0", "7992", kind, sm, *["-"] * (metrics - 1), "x"]) + "\n"


@pytest.mark.parametrize(
    "text",
    [
        _pmon_row(),  # A row before any header.
        "#Date Time gpu pid type sm mem enc dec jpg ofa fb command\n",  # Header without ccpm.
        PMON_HEADER_TEXT + _pmon_row(sm="5%"),
        PMON_HEADER_TEXT + _pmon_row(kind="X"),
        PMON_HEADER_TEXT + _pmon_row(metrics=7),
    ],
)
def test_pmon_refuses_rows_before_a_header_changed_headers_and_bad_values(text):
    with pytest.raises(InvalidMeasurement, match="pmon_unreadable"):
        parse_pmon(text)


# Section 9 item 16 (rules part): nvidia-powerd inactive --------------------------------
def _host(state):
    return HostSample(0.0, True, None, None, 7.9, (), (), True, None, state)


@pytest.mark.parametrize("state,changed", [("inactive", False), ("active", True), (None, True), ("", True)])
def test_powerd_state_is_a_per_sample_condition_on_linux_only(state, changed):
    from ledger.perf_gate import _host_issues

    contract = PerfContract()
    assert ("nvidia_powerd_changed" in _host_issues(contract, [_host("inactive"), _host(state)])) is changed
    windows = PerfContract.windows()
    assert "nvidia_powerd_changed" not in _host_issues(windows, [_host(state)])


@pytest.mark.parametrize("state,refused", [("inactive", False), ("active", True), (None, True)])
def test_preflight_refuses_an_active_or_unreadable_powerd(state, refused):
    gpu = gpu_samples(ARM2)[0]
    failures = preflight_conditions(PerfContract(), _host(state), gpu, Checklist(True, None, None, ()))
    assert ("nvidia_powerd_changed" in {f.code for f in failures}) is refused


# 4.12 rule 3 report (5C review S1, S2) ---------------------------------------------------
def test_arm1_rule3_report_counts_only_samples_outside_decode_windows():
    report = sw_thermal_outside_decode(PerfContract(), evidence(ARM1), requests(ARM1))
    # Independent 5C replay (scratchpad/run9-5a-review-2026-11-21.md, item 2 / S2).
    assert report == {
        "count": 191,
        "phases": {"after_scoring": 10, "cold": 174, "request_edge": 7},
        "temperature_min_c": 38,
        "temperature_max_c": 73,
    }


def test_rule3_cold_phase_includes_the_cold_completion_instant():
    base = evidence(ARM2)
    samples = [replace(s, throttle_bits=s.throttle_bits & ~SW_THERMAL_SLOWDOWN_BIT) for s in base.gpu]
    at_end = next(i for i, s in enumerate(samples) if s.timestamp > base.load_started_at)
    samples[at_end] = replace(samples[at_end], throttle_bits=0x24)
    probe = SimpleNamespace(
        gpu=tuple(samples), load_started_at=base.load_started_at, cold_completed_at=samples[at_end].timestamp
    )
    report = sw_thermal_outside_decode(PerfContract(), probe, requests(ARM2))
    assert report["phases"] == {"cold": 1} and report["count"] == 1


def test_linux_codes_have_named_audit_checks_and_the_windows_view_is_unchanged():
    from ledger.perf_evidence import GUARD_CHECKS, LINUX_GUARD_CHECKS

    linux_codes = {code for _, names in LINUX_GUARD_CHECKS.values() for code in names}
    assert {
        "sw_thermal_slowdown_in_decode",
        "enforced_power_limit_changed",
        "nvidia_powerd_changed",
    } <= linux_codes
    assert {"gpu_process_identity_unreadable", "processes_max_gap_exceeded"} <= linux_codes
    assert not linux_codes & {code for _, names in GUARD_CHECKS.values() for code in names}
    assert not set(LINUX_GUARD_CHECKS) & set(GUARD_CHECKS)
