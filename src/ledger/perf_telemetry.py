"""Run 8B Gate 2 telemetry: injected runners/clocks; nothing starts on import.

Fixtures/fakes are CORRECTNESS ONLY, not performance evidence. Exact captured
CSV columns are supported, including repeated headers. The utilization.gpu
column is VERIFIED in the owner's additional 2026-10-17 capture. Its guard
sensitivity remains UNVERIFIED. NVIDIA docs provenance:
https://docs.nvidia.com/deploy/nvidia-smi/index.html
Missing required values stay None and cannot silently pass the Gate 1 core.
Field-by-field provenance: docs/results/run8b-gate2-collector.md.
"""

from __future__ import annotations

import csv
import io
import math
import re
import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from ledger.perf_collector import JsonlJournal, strict_json
from ledger.perf_contract import GuardParameters, readable_text
from ledger.perf_gate import GpuSample, InvalidMeasurement, ProcessSample, gap_issues

GPU_FIELDS = (
    "timestamp",
    "pstate",
    "clocks.current.sm",
    "clocks.current.memory",
    "power.draw",
    "temperature.gpu",
    "memory.used",
    "memory.total",
    "clocks_event_reasons.active",
)
GPU_HEADERS = (
    "timestamp",
    "pstate",
    "clocks.current.sm [MHz]",
    "clocks.current.memory [MHz]",
    "power.draw [W]",
    "temperature.gpu",
    "memory.used [MiB]",
    "memory.total [MiB]",
    "clocks_event_reasons.active",
)
# Amendment 5 (Linux): the recorded probe layout, VERIFIED in
# docs/results/evidence/linux-probe-20261111/loaded-*/gpu.csv:1. It adds `enforced.power.limit`
# (4.5 rule 3, a guard channel) after power.draw; utilization precedes the reason mask. The named
# clocks_event_reasons.* fields (4.12) are not here: no recording shows their CSV headers
# (UNVERIFIED, added with the Linux sampler in Run 9 5B and checked at gpu-smoke).
ENFORCED_LIMIT_HEADER = "enforced.power.limit [W]"
LINUX_GPU_FIELDS = (
    *GPU_FIELDS[:5],
    "enforced.power.limit",
    *GPU_FIELDS[5:8],
    "utilization.gpu",
    GPU_FIELDS[8],
)
# Amendment 5 4.12 / section 9 item 14: the named reason fields, recorded beside the raw mask so the
# driver's mapping can be checked at gpu-smoke. Query names from `nvidia-smi --help-query-gpu`
# (A5:909-914); UNVERIFIED on 595.99.02 until gpu-smoke (a wrong name makes nvidia-smi refuse the
# query, so the GPU channel fails loudly, never silently). Their CSV headers are unrecorded, so the
# parser accepts any trailing header that starts with this prefix, as record-only columns.
NAMED_REASON_PREFIX = "clocks_event_reasons."
LINUX_REASON_FIELDS = tuple(
    NAMED_REASON_PREFIX + name
    for name in (
        "gpu_idle",
        "applications_clocks_setting",
        "sw_power_cap",
        "hw_slowdown",
        "hw_thermal_slowdown",
        "hw_power_brake_slowdown",
        "sw_thermal_slowdown",
        "sync_boost",
    )
)
# Required by the approved idle-load guard; VERIFIED in query-with-util.csv.
# Its header precedes throttle bits. The old nine-column capture lacks it.
UTILIZATION_HEADER = "utilization.gpu [%]"
LINUX_GPU_HEADERS = (
    *GPU_HEADERS[:5],
    ENFORCED_LIMIT_HEADER,
    *GPU_HEADERS[5:8],
    UTILIZATION_HEADER,
    GPU_HEADERS[8],
)


def run_command(argv: tuple[str, ...], *, timeout: float) -> subprocess.CompletedProcess:
    """Only explicit caller invocation launches a command; no shell or retries."""
    return subprocess.run(  # noqa: S603 - callers construct fixed argument vectors; no shell.
        argv,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="strict",
        timeout=timeout,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _number(text: str, unit: str = "", *, integer: bool = True) -> int | float | None:
    pattern = r"\d+" if integer else r"\d+(?:\.\d+)?"
    suffix = rf" {re.escape(unit)}" if unit else ""
    if re.fullmatch(pattern + suffix, text) is None:
        return None
    value = text.removesuffix(" " + unit) if unit else text
    try:
        result = int(value) if integer else float(value)
        return result if math.isfinite(result) else None
    except (ValueError, OverflowError):
        return None


@dataclass(frozen=True, slots=True)
class GpuReading:
    source_timestamp: str
    pstate: str | None
    sm_clock_mhz: int | None
    memory_clock_mhz: int | None
    power_draw_w: float | None
    temperature_c: int | None
    memory_used_mib: int | None
    memory_total_mib: int | None
    throttle_bits: int | None
    utilization_pct: int | None
    raw: dict[str, str]
    issues: tuple[str, ...]
    enforced_power_limit_w: float | None = None  # Linux layout only.


def _linux_header_with_named_reasons(cells: tuple[str, ...]) -> bool:
    extra = cells[len(LINUX_GPU_HEADERS) :]
    return (
        cells[: len(LINUX_GPU_HEADERS)] == LINUX_GPU_HEADERS
        and 0 < len(extra) == len(set(extra))
        and all(c.startswith(NAMED_REASON_PREFIX) and len(c) > len(NAMED_REASON_PREFIX) for c in extra)
    )


def parse_gpu_csv(text: str) -> tuple[GpuReading, ...]:
    """Read captured units/headers exactly; never use wall time as perf_counter.

    The owner's utilization capture puts utilization before throttle bits.
    The earlier appended-column variant and nine-column capture stay supported.
    Unknown/reordered columns, truncation and header-only output are errors.
    """
    header, readings = None, []
    try:
        for cells in csv.reader(io.StringIO(text.lstrip("\ufeff")), skipinitialspace=True, strict=True):
            if not cells or all(not cell.strip() for cell in cells):
                continue
            cells = tuple(cell.strip() for cell in cells)
            if cells in {
                GPU_HEADERS,
                (*GPU_HEADERS, UTILIZATION_HEADER),
                (*GPU_HEADERS[:-1], UTILIZATION_HEADER, GPU_HEADERS[-1]),
                LINUX_GPU_HEADERS,
            } or _linux_header_with_named_reasons(cells):
                if header is not None and cells != header:
                    raise InvalidMeasurement("gpu_header_changed")
                header = cells  # Repeated headers before EVERY captured sample are valid.
                continue
            if header is None or len(cells) != len(header):
                raise InvalidMeasurement("gpu_csv_shape_unreadable")
            raw = dict(zip(header, cells, strict=True))
            issues = []
            try:
                datetime.strptime(raw["timestamp"], "%Y/%m/%d %H:%M:%S.%f")
            except ValueError:
                issues.append("timestamp_unreadable")
            pstate = raw["pstate"] if re.fullmatch(r"P\d+", raw["pstate"]) else None
            sm = _number(raw[GPU_HEADERS[2]], "MHz")
            memory_clock = _number(raw[GPU_HEADERS[3]], "MHz")
            power = _number(raw[GPU_HEADERS[4]], "W", integer=False)  # RECORD ONLY, N/A permitted.
            temperature = _number(raw[GPU_HEADERS[5]])
            used, total = _number(raw[GPU_HEADERS[6]], "MiB"), _number(raw[GPU_HEADERS[7]], "MiB")
            bits = raw[GPU_HEADERS[8]]
            bits = int(bits, 16) if re.fullmatch(r"0x[0-9a-fA-F]+", bits) else None
            for name, value in (
                ("pstate", pstate),
                ("sm_clock_mhz", sm),
                ("memory_clock_mhz", memory_clock),
                ("temperature_c", temperature),
                ("memory_used_mib", used),
                ("memory_total_mib", total),
                ("throttle_bits", bits),
            ):
                if value is None:
                    issues.append(name + "_unreadable")
            limit = None
            if ENFORCED_LIMIT_HEADER in raw:
                limit = _number(raw[ENFORCED_LIMIT_HEADER], "W", integer=False)
                if limit is None:
                    issues.append("enforced_power_limit_unreadable")
            utilization = _number(raw[UTILIZATION_HEADER], "%") if UTILIZATION_HEADER in raw else None
            if UTILIZATION_HEADER in raw and (utilization is None or not 0 <= utilization <= 100):
                utilization = None
                issues.append("utilization_unreadable")
            readings.append(
                GpuReading(
                    raw["timestamp"],
                    pstate,
                    sm,
                    memory_clock,
                    power,
                    temperature,
                    used,
                    total,
                    bits,
                    utilization,
                    raw,
                    tuple(issues),
                    limit,
                )
            )
    except (csv.Error, TypeError, AttributeError) as exc:
        raise InvalidMeasurement("gpu_csv_unreadable") from exc
    if not readings:
        raise InvalidMeasurement("gpu_samples_missing")
    return tuple(readings)


def parse_nvidia_version(text: str) -> dict[str, str]:
    names = {
        "NVIDIA-SMI version": "nvidia_smi",
        "NVML version": "nvml",
        "DRIVER version": "driver",
        "CUDA Version": "cuda",
    }
    result = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() in names and readable_text(value.strip()):
            result[names[key.strip()]] = value.strip()
    if set(result) != set(names.values()):
        raise InvalidMeasurement("nvidia_version_unreadable")
    return result


def parse_conditions(text: str) -> dict:
    """Captured condition shape; boot/process starts are RECORD ONLY extras.

    BatteryStatus is retained verbatim, not substituted for an AC-status API.
    This fixture has no scheme-settings hash, engines, identities or CPU counter.
    Their collection/coverage is UNVERIFIED; never fabricate passing guards.
    """
    result = strict_json(text)
    result.setdefault("boot_time", None)
    processes = result.get("ollama_processes")
    if isinstance(processes, list) and all(isinstance(p, dict) for p in processes):
        for process in processes:
            process.setdefault("start", None)
    else:
        result["ollama_processes"] = None
    return result


# Adapted from the owner's capture-fixtures.ps1; it is data/code for FUTURE
# owner-invoked collection, never executed by fixture tests. No GPU/Ollama call.
WINDOWS_CONDITIONS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$os = Get-CimInstance Win32_OperatingSystem
$boot = $null
try { $boot = $os.LastBootUpTime.ToString('o') } catch {}
$procs = $null
try {
    $procs = @(Get-Process | Where-Object { $_.Name -like 'ollama*' } | ForEach-Object {
        $processStart = $null
        try { $processStart = $_.StartTime.ToString('o') } catch {}
        @{ name = $_.Name; id = $_.Id; start = $processStart }
    })
} catch {}
[ordered]@{
    captured_at = (Get-Date).ToString('o')
    boot_time = $boot
    free_ram_gib = $os.FreePhysicalMemory / 1MB
    ollama_processes = $procs
    battery_status = (Get-CimInstance Win32_Battery | Select-Object -First 1 -ExpandProperty BatteryStatus)
    power_scheme = ((& powercfg /getactivescheme) -join ' ')
} | ConvertTo-Json -Depth 4 -Compress
"""


@dataclass(frozen=True, slots=True)
class ConditionsCapture:
    started_at: float
    ended_at: float
    raw: str
    conditions: dict | None
    error: str | None


def capture_conditions(
    *, runner=run_command, clock=time.perf_counter, journal: JsonlJournal | None = None, timeout_s: float = 3
) -> ConditionsCapture:
    started, raw, parsed, error = clock(), "", None, None
    try:
        completed = runner(
            ("powershell.exe", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_CONDITIONS_SCRIPT),
            timeout=timeout_s,
        )
        raw = completed.stdout
        if completed.returncode:
            raise InvalidMeasurement("conditions_command_failed")
        parsed = parse_conditions(raw)
    except (OSError, subprocess.TimeoutExpired, InvalidMeasurement) as exc:
        error = str(exc) if isinstance(exc, InvalidMeasurement) else type(exc).__name__
    result = ConditionsCapture(started, clock(), raw, parsed, error)
    if journal:
        journal.write({"kind": "conditions", "clock": "perf_counter", **asdict(result)})
    return result


@dataclass(frozen=True, slots=True)
class GpuCapture:
    query_started_at: float
    query_ended_at: float
    source_timestamp: str | None
    sample: GpuSample | None
    reading: GpuReading | None
    raw_stdout: str
    raw_stderr: str
    error: str | None

    @property
    def exit_code(self) -> int | None:
        return 2 if self.error else None


class NvidiaSampler:
    """One explicitly invoked query per poll, with actual receipt-time coverage.

    Optional iteration targets registered 250 ms; process cost/jitter and field
    availability are UNVERIFIED until owner validation. Never backfill samples
    at scheduled timestamps or convert nvidia-smi's wall clock to monotonic time.
    A separate thread can consume iter_samples DURING the owner's requests.
    """

    def __init__(
        self,
        rules: GuardParameters,
        *,
        runner=run_command,
        clock=time.perf_counter,
        journal: JsonlJournal | None = None,
    ):
        self.rules, self.runner, self.clock, self.journal = rules, runner, clock, journal
        self.captures: list[GpuCapture] = []

    def sample(self) -> GpuCapture:
        start, raw, stderr, reading, sample, error = self.clock(), "", "", None, None, None
        try:
            fields = (*GPU_FIELDS, "utilization.gpu")
            completed = self.runner(
                ("nvidia-smi", "--query-gpu=" + ",".join(fields), "--format=csv"),
                timeout=self.rules.max_gpu_gap_s,
            )
            raw, stderr = completed.stdout, completed.stderr
            if completed.returncode:
                raise InvalidMeasurement("gpu_command_failed")
            rows = parse_gpu_csv(raw)
            if len(rows) != 1:
                raise InvalidMeasurement("gpu_device_or_sample_ambiguous")
            reading = rows[0]
        except (OSError, UnicodeError, subprocess.TimeoutExpired, InvalidMeasurement) as exc:
            error = str(exc) if isinstance(exc, InvalidMeasurement) else type(exc).__name__
        end = self.clock()
        if (
            type(end) not in (int, float)
            or type(start) not in (int, float)
            or not (math.isfinite(start) and math.isfinite(end) and end >= start)
        ):
            error = "clock_unreadable"
        if reading is not None:
            sample = GpuSample(
                end,
                reading.pstate,
                reading.sm_clock_mhz,
                reading.memory_clock_mhz,
                reading.temperature_c,
                reading.throttle_bits,
                reading.utilization_pct,
                reading.memory_used_mib,
                reading.power_draw_w,
                reading.enforced_power_limit_w,
            )
            if reading.issues or reading.utilization_pct is None:
                error = error or "gpu_required_fields_unreadable"
        result = GpuCapture(
            start, end, reading.source_timestamp if reading else None, sample, reading, raw, stderr, error
        )
        self.captures.append(result)
        if self.journal:
            self.journal.write({"kind": "gpu", "clock": "perf_counter", **asdict(result)})
        return result

    def coverage(self, start: float, end: float) -> tuple[str, ...]:
        issues = gap_issues(
            tuple(c.sample.timestamp for c in self.captures if c.sample is not None),
            start,
            end,
            max_gap_s=self.rules.max_gpu_gap_s,
            delayed_threshold_s=self.rules.delayed_gpu_gap_s,
            max_delayed_fraction=self.rules.max_delayed_gpu_fraction,
        )
        return (("telemetry_capture_failed",) if any(c.error for c in self.captures) else ()) + issues

    def iter_samples(self, stop: Callable[[], bool], *, sleep=time.sleep) -> Iterator[GpuCapture]:
        while not stop():
            start = self.clock()
            yield self.sample()
            # No catch-up bursts or fabricated timestamps after a slow query.
            remaining = self.rules.gpu_period_s - (self.clock() - start)
            if remaining > 0 and not stop():
                sleep(remaining)


# Amendment 5 4.9 and section 9 item 18: `nvidia-smi pmon -d 1 -s um -o DT` (one long-lived process,
# the channel itself is Run 9 5B). Layout VERIFIED in
# docs/results/evidence/linux-probe-20261111/loaded-*/pmon.txt:1-2.
PMON_HEADER = (
    "#Date",
    "Time",
    "gpu",
    "pid",
    "type",
    "sm",
    "mem",
    "enc",
    "dec",
    "jpg",
    "ofa",
    "fb",
    "ccpm",
    "command",
)
PMON_UNITS = ("#YYYYMMDD", "HH:MM:SS", "Idx", "#", "C/G", "%", "%", "%", "%", "%", "%", "MB", "MB", "name")
PMON_METRICS = ("sm", "mem", "enc", "dec", "jpg", "ofa", "fb", "ccpm")


@dataclass(frozen=True, slots=True)
class PmonRow:
    """One pmon row. Metric values are None where pmon printed `-` ("no value reported").

    `-` is not zero and not busy (Amendment 5 4.9). `stamp` is pmon's local `YYYYMMDD HH:MM:SS`
    (1 s resolution); converting it to the run clock is the channel's job.
    """

    stamp: str
    gpu: int
    pid: int
    type: str
    metrics: dict[str, int | None]
    command: str


def _pmon_row(line: str) -> PmonRow:
    cells = line.split(None, len(PMON_HEADER) - 1)
    if len(cells) != len(PMON_HEADER):
        raise InvalidMeasurement("pmon_unreadable")
    date, time_, gpu, pid, kind, *values, command = cells
    try:
        datetime.strptime(f"{date} {time_}", "%Y%m%d %H:%M:%S")
    except ValueError as exc:
        raise InvalidMeasurement("pmon_unreadable") from exc
    if not (gpu.isdigit() and pid.isdigit()) or kind not in {"C", "G", "C+G"}:
        raise InvalidMeasurement("pmon_unreadable")
    metrics = {}
    for name, value in zip(PMON_METRICS, values, strict=True):
        if value == "-":
            metrics[name] = None
        elif value.isdigit():
            metrics[name] = int(value)
        else:
            raise InvalidMeasurement("pmon_unreadable")
    return PmonRow(f"{date} {time_}", int(gpu), int(pid), kind, metrics, command.strip())


def parse_pmon(text: str) -> tuple[PmonRow, ...]:
    """Skip repeated `#` header pairs (pmon reprints them), read `-` as no value, refuse anything else.

    A header that differs from the registered layout, a row before the first header, a wrong column
    count, a non-numeric metric or an unknown process type is `pmon_unreadable`.
    """
    rows, seen_header = [], False
    for line in text.lstrip("\ufeff").splitlines():
        if not line.strip():
            continue
        if line.startswith("#"):
            if tuple(line.split()) not in (PMON_HEADER, PMON_UNITS):
                raise InvalidMeasurement("pmon_unreadable")
            seen_header = True
            continue
        if not seen_header:
            raise InvalidMeasurement("pmon_unreadable")
        rows.append(_pmon_row(line))
    return tuple(rows)


PMON_ARGV = ("nvidia-smi", "pmon", "-d", "1", "-s", "um", "-o", "DT")  # Amendment 5 4.9, one process.
OLLAMA_CGROUP = "ollama.service"


def read_is_ollama(pid: int, root: Path = Path("/")) -> bool | None:
    """Amendment 5 4.8: Ollama by control group. None when `/proc/<pid>/cgroup` is unreadable
    (the process exited, or another user's entry is hidden); never inferred from the name."""
    try:
        text = (root / "proc" / str(pid) / "cgroup").read_text(encoding="utf-8")
    except OSError:
        return None
    return any(line.rstrip().endswith("/" + OLLAMA_CGROUP) for line in text.splitlines())


class PmonLineParser:
    """Streaming parse for the pmon LoopReader: header lines return None, rows become samples.

    The control group is read when the row is received, while the process is most likely alive.
    """

    def __init__(self, is_ollama=read_is_ollama):
        self.is_ollama, self.seen_header = is_ollama, False

    def __call__(self, line: str, received_at: float):
        text = line.strip("\r\n").lstrip("\ufeff")
        if not text.strip():
            return None
        if text.startswith("#"):
            if tuple(text.split()) not in (PMON_HEADER, PMON_UNITS):
                raise InvalidMeasurement("pmon_unreadable")
            self.seen_header = True
            return None
        if not self.seen_header:
            raise InvalidMeasurement("pmon_row_before_header")
        row = _pmon_row(text)
        sample = ProcessSample(
            received_at,
            row.stamp,
            row.pid,
            row.type,
            row.command,
            row.metrics["sm"],
            row.metrics["fb"],
            self.is_ollama(row.pid),
        )
        return sample, {"raw": text}


def pmon_by_pid(rows: tuple[PmonRow, ...]) -> dict[int, tuple[PmonRow, ...]]:
    """Rows keyed by pid, in recorded order (two successive samples = two successive rows of a pid)."""
    keyed: dict[int, list[PmonRow]] = {}
    for row in rows:
        keyed.setdefault(row.pid, []).append(row)
    return {pid: tuple(found) for pid, found in keyed.items()}
