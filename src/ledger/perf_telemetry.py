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

from ledger.perf_collector import JsonlJournal, strict_json
from ledger.perf_contract import GuardParameters, readable_text
from ledger.perf_gate import GpuSample, InvalidMeasurement, gap_issues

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
# Required by the approved idle-load guard; VERIFIED in query-with-util.csv.
# Its header precedes throttle bits. The old nine-column capture lacks it.
UTILIZATION_HEADER = "utilization.gpu [%]"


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
            }:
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
