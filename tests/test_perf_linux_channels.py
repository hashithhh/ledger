"""CORRECTNESS ONLY: Run 9 5B Linux channels (Amendment 5 4.8, 4.9, section 9 items 1, 5, 6, 14, 18).

The pmon recordings are replayed through the streaming parser and the gate's process rules; the
host line parser and the Linux GPU query are checked against the registered shapes. Nothing real runs.
"""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from ledger.perf_contract import PerfContract
from ledger.perf_evidence import evidence_from_document
from ledger.perf_gate import InvalidMeasurement, ProcessSample, _process_issues
from ledger.perf_host_linux import LINUX_HOST_KEYS, linux_host_argv, parse_linux_host_line
from ledger.perf_loop import nvidia_loop_argv
from ledger.perf_telemetry import (
    LINUX_GPU_FIELDS,
    LINUX_GPU_HEADERS,
    LINUX_REASON_FIELDS,
    PMON_ARGV,
    PmonLineParser,
    parse_gpu_csv,
    read_is_ollama,
)

PROBE = Path(__file__).resolve().parents[1] / "docs" / "results" / "evidence" / "linux-probe-20261111"
ARM2 = PROBE / "loaded-20261111T212811"


def contract(allow=("gnome-shell",)):
    return replace(PerfContract(), process_allowlist=allow)


def stream(path: Path, is_ollama, period=0.05):
    """Feed every line as the LoopReader would; receipt time grows per line."""
    parser, samples = PmonLineParser(is_ollama), []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        parsed = parser(line, 1000.0 + n * period)
        if parsed is not None:
            samples.append(parsed[0])
    return samples


def span(samples, pad=0.5):
    return SimpleNamespace(
        processes=tuple(samples),
        monitor_start=samples[0].timestamp - pad,
        monitor_end=samples[-1].timestamp + pad,
    )


def recorded_identity(path: Path):
    """Ollama by control group as the probe found it: llama-server pids sit in ollama.service."""
    pids = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        cells = line.split()
        pids[int(cells[3])] = cells[-1] == "llama-server"
    return pids.get


# --- pmon channel ---------------------------------------------------------------------------
def test_the_channel_is_one_long_lived_pmon_process_with_the_registered_flags():
    assert PMON_ARGV == ("nvidia-smi", "pmon", "-d", "1", "-s", "um", "-o", "DT")


def test_streaming_the_recorded_pmon_reads_every_row_and_skips_repeated_headers():
    text = (ARM2 / "pmon.txt").read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if line.strip() and not line.startswith("#")]
    samples = stream(ARM2 / "pmon.txt", recorded_identity(ARM2 / "pmon.txt"))
    assert len(samples) == len(rows) == 1439
    shell = [s for s in samples if s.command == "gnome-shell"]
    assert shell and all(s.sm_pct is None and s.is_ollama is False for s in shell)


def test_the_recorded_arm_passes_the_process_rules_with_gnome_shell_allowlisted():
    samples = stream(ARM2 / "pmon.txt", recorded_identity(ARM2 / "pmon.txt"))
    assert _process_issues(contract(), span(samples)) == []


def test_an_unlisted_process_or_a_foreign_llama_server_is_unexpected():
    samples = stream(ARM2 / "pmon.txt", recorded_identity(ARM2 / "pmon.txt"))
    assert "unexpected_gpu_process" in _process_issues(contract(allow=()), span(samples))
    foreign = [replace(s, is_ollama=False) if s.command == "llama-server" else s for s in samples]
    assert "unexpected_gpu_process" in _process_issues(
        contract(), span(foreign)
    )  # 4.8: outside ollama.service.


def test_an_unreadable_control_group_fails_closed():
    samples = stream(ARM2 / "pmon.txt", recorded_identity(ARM2 / "pmon.txt"))
    first = next(i for i, s in enumerate(samples) if s.command == "llama-server")
    samples[first] = replace(samples[first], is_ollama=None)  # The one-row load-time pid (A5 4.8).
    assert _process_issues(contract(), span(samples)) == ["gpu_process_identity_unreadable"]


def _with_shell_load(samples, values):
    out, n = [], 0
    for s in samples:
        if s.command == "gnome-shell" and n < len(values):
            s = replace(s, sm_pct=values[n])
            n += 1
        out.append(s)
    return out


@pytest.mark.parametrize(
    "values,busy",
    [
        ([6, 6], True),  # Two successive rows of the same pid over 5 %.
        ([6, 5, 6], False),  # 5 is not over 5.
        ([6, None, 6], False),  # `-` is not busy and breaks the streak.
        ([5, 5, 5], False),
        ([0, 99, 99], True),
    ],
)
def test_a_non_ollama_process_is_busy_only_after_two_successive_rows_over_5_pct(values, busy):
    samples = _with_shell_load(stream(ARM2 / "pmon.txt", recorded_identity(ARM2 / "pmon.txt")), values)
    assert ("competing_gpu_load" in _process_issues(contract(), span(samples))) is busy


def test_ollama_utilisation_is_never_competing_load():
    samples = stream(ARM2 / "pmon.txt", recorded_identity(ARM2 / "pmon.txt"))
    samples = [replace(s, sm_pct=99) if s.command == "llama-server" else s for s in samples]
    assert "competing_gpu_load" not in _process_issues(contract(), span(samples))


def test_pmon_silence_longer_than_the_host_gap_limit_is_exit_2():
    samples = stream(ARM2 / "pmon.txt", recorded_identity(ARM2 / "pmon.txt"), period=0.05)
    assert _process_issues(contract(), span(samples)) == []
    late = [
        replace(s, timestamp=s.timestamp + 3.5) if i > len(samples) // 2 else s for i, s in enumerate(samples)
    ]
    assert "processes_max_gap_exceeded" in _process_issues(contract(), span(late))
    empty = SimpleNamespace(processes=(), monitor_start=0.0, monitor_end=10.0)
    assert _process_issues(contract(), empty) == ["processes_samples_missing"]


def test_the_streaming_parser_refuses_rows_before_a_header_and_changed_headers():
    parser = PmonLineParser(lambda pid: True)
    row = " ".join(["20261111", "21:28:12", "0", "7992", "G", *["-"] * 6, "1", "0", "x"])
    with pytest.raises(InvalidMeasurement):
        parser(row, 1.0)
    with pytest.raises(InvalidMeasurement):
        parser("#Date Time gpu pid type sm mem", 1.0)


def test_control_group_identity_reads_proc_and_is_none_when_unreadable(tmp_path):
    (tmp_path / "proc" / "10").mkdir(parents=True)
    (tmp_path / "proc" / "10" / "cgroup").write_text("0::/system.slice/ollama.service\n")
    (tmp_path / "proc" / "11").mkdir(parents=True)
    (tmp_path / "proc" / "11" / "cgroup").write_text("0::/user.slice/user-1000.slice/session-2.scope\n")
    (tmp_path / "proc" / "12").mkdir(parents=True)
    (tmp_path / "proc" / "12" / "cgroup").write_text("0::/system.slice/not-ollama.service.d/x\n")
    assert read_is_ollama(10, tmp_path) is True
    assert read_is_ollama(11, tmp_path) is False
    assert read_is_ollama(12, tmp_path) is False
    assert read_is_ollama(13, tmp_path) is None


def test_process_samples_survive_the_evidence_document_round_trip():
    sample = ProcessSample(1.0, "20261111 21:28:12", 7992, "G", "gnome-shell", None, 1, False)
    base = {
        "contract_sha256": "0" * 64,
        "hardware": dict.fromkeys(
            (
                "gpu_name",
                "driver_version",
                "gpu_memory_mib",
                "power_default_limit_w",
                "power_max_limit_w",
                "performance_mode",
            )
        ),
        "monitor_start": 0.0,
        "monitor_end": 1.0,
        "load_started_at": 0.5,
        "cold_completed_at": 0.6,
        "preload_model_absent": True,
        "preload_memory_mib": 12,
        "owner_no_competing_jobs": True,
        "warmup": [],
        "attempts": [],
        "gpu": [],
        "host": [],
        "residency": [],
    }
    assert evidence_from_document(base).processes == ()  # Older and Windows documents.
    row = {name: getattr(sample, name) for name in ProcessSample.__slots__}
    linux = evidence_from_document({**base, "processes": [row]})
    assert linux.processes == (sample,)


# --- host channel ---------------------------------------------------------------------------
def host_line(**changes):
    values = dict.fromkeys(LINUX_HOST_KEYS)
    values.update(
        captured_at="2026-11-21T00:00:00+00:00",
        ac_online=True,
        power_profile="balanced",
        platform_profile="balanced-performance",
        nvidia_powerd_state="inactive",
        nvidia_powerd_cgroup_present=False,
        auto_power_profile_timer_state="inactive",
        power_settings_sha256="a" * 64,
        free_ram_gib=7.96,
        idle_input_s=12.5,
        foreground_non_ascii=False,
    )
    values.update(changes)
    return json.dumps(values)


def test_the_host_line_maps_guard_fields_onto_host_sample():
    sample, detail = parse_linux_host_line(host_line(), 5.0)
    assert sample.timestamp == 5.0 and sample.ac_online is True and sample.power_scheme_guid is None
    assert sample.power_settings_sha256 == "a" * 64 and sample.free_ram_gib == 7.96
    assert sample.nvidia_powerd_state == "inactive" and sample.counters_readable is True
    assert sample.process_identities == () and sample.engines == ()
    assert detail["idle_input_s"] == 12.5 and detail["foreground_process"] is None


@pytest.mark.parametrize("line", ['{"ac_online": true}', "not json", host_line()[:-1] + ', "extra": 1}'])
def test_a_wrong_host_line_shape_is_unreadable(line):
    with pytest.raises(InvalidMeasurement):
        parse_linux_host_line(line, 1.0)


def test_a_bad_idle_value_is_null_report_only():
    _, detail = parse_linux_host_line(host_line(idle_input_s=-1), 1.0)
    assert detail["idle_input_s"] is None


def test_the_host_argv_runs_this_interpreter_on_the_sampler_module():
    argv = linux_host_argv()
    assert argv[1:] == ("-m", "ledger.perf_host_linux", "--period", "1.0")


# --- GPU channel ----------------------------------------------------------------------------
def test_the_linux_gpu_query_is_the_probe_query_plus_the_named_reason_fields():
    rules = PerfContract().guards
    argv = nvidia_loop_argv(rules, linux=True)
    fields = argv[1].removeprefix("--query-gpu=").split(",")
    assert tuple(fields[:11]) == LINUX_GPU_FIELDS and tuple(fields[11:]) == LINUX_REASON_FIELDS
    assert "clocks_event_reasons.sw_thermal_slowdown" in fields and argv[3] == "--loop-ms=250"
    assert nvidia_loop_argv(rules) == nvidia_loop_argv(rules, linux=False)  # Windows unchanged.


def test_named_reason_columns_are_accepted_as_record_only_after_the_linux_layout():
    rows = (ARM2 / "gpu.csv").read_text(encoding="utf-8").splitlines()[:3]
    extra = ["clocks_event_reasons.sw_thermal_slowdown", "clocks_event_reasons.hw_slowdown"]
    text = "\n".join([rows[0] + ", " + ", ".join(extra), *(r + ", Not Active, Not Active" for r in rows[1:])])
    readings = parse_gpu_csv(text)
    assert len(readings) == 2 and readings[0].issues == () and readings[0].enforced_power_limit_w == 60.0
    assert readings[0].raw["clocks_event_reasons.sw_thermal_slowdown"] == "Not Active"
    assert tuple(c.strip() for c in rows[0].split(",")) == LINUX_GPU_HEADERS


@pytest.mark.parametrize(
    "bad",
    ["clocks_event_reasons.", "power.draw.average [W]", "clocks_event_reasons.x, clocks_event_reasons.x"],
)
def test_other_trailing_columns_are_still_refused(bad):
    rows = (ARM2 / "gpu.csv").read_text(encoding="utf-8").splitlines()[:2]
    width = len([c for c in bad.split(",")])
    text = rows[0] + ", " + bad + "\n" + rows[1] + ", x" * width
    with pytest.raises(InvalidMeasurement):
        parse_gpu_csv(text)
