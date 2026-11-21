"""Run 8B Gate 4 telemetry loops: ONE long-running process per channel; nothing starts on import.

GPU: a single `nvidia-smi --query-gpu=... --format=csv --loop-ms=250` process,
each line parsed by Gate 2's `parse_gpu_csv` (Gate 2's per-poll NvidiaSampler
is unchanged and unused here). Host: a single PowerShell loop emitting one JSON
object per ~1 s. Residency: a periodic `capture_residency` (Gate 2) thread.

Host counters persist across iterations. Their first NextValue is a priming
zero, never activity evidence: each new counter has a blind sampling interval
(about one second) before its second read. Instance discovery every 5 s adds
up to 5 s plus one loop's scheduling delay before priming a new engine;
short-lived engines can be missed.
Initial CPU priming delays the first JSON sample rather than reporting zero.
Power scheme GUID is read each iteration; the settings hash is a snapshot
refreshed at startup and on GUID change. Same-GUID settings edits are not
detected: freeze settings during a run; this is not continuous settings hashing.

Input idle seconds and foreground process name are report-only, kept out of
HostSample/core evidence. P/Invoke compiles once per sampler process (estimated
additional 0.2-2 s, UNVERIFIED on the owner's machine). API/compile failures
yield null fields. Foreground names are printable ASCII only; other names
become null with foreground_non_ascii=true. Console UTF-8 setup is best-effort,
so failure of this optional setup cannot terminate the sampler at startup.
No window title or command line is read. Unsigned tick
subtraction wraps modulo 2**32 ms (about 49.7 days); it cannot detect multiple
wraps. Last-input data is session-specific and may be nonmonotonic with SendInput.
API semantics/runtime and compile cost remain UNVERIFIED here; Microsoft references:
https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getlastinputinfo
https://learn.microsoft.com/en-us/dotnet/api/system.environment.tickcount
https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getforegroundwindow
https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getwindowthreadprocessid

A channel whose process exits, stalls (no sample for longer than its registered
maximum gap) or stays silent after start latches an explicit failure reason; a
run with any latched failure is exit 2, never a silent gap. Receipt times use
the injected clock (perf_counter); nvidia-smi wall timestamps are kept as text.

VERIFIED (owner capture scratchpad/guard-probe-20261016-230001/clocks.csv):
with `--format=csv -lms 250` nvidia-smi prints one header then one row per
iteration. UNVERIFIED: per-line flushing when stdout is a pipe (a buffered
burst shows up as a stall or gap, i.e. exit 2), and every host-script channel
(AC, scheme-settings hash, engine identities, CPU) on this laptop.
"""

from __future__ import annotations

import base64
import math
import re
import statistics
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from ledger.perf_collector import JsonlJournal, strict_json
from ledger.perf_contract import GuardParameters
from ledger.perf_gate import EngineActivity, GpuSample, HostSample, InvalidMeasurement, ResidencySample
from ledger.perf_telemetry import (
    GPU_FIELDS,
    LINUX_GPU_FIELDS,
    LINUX_REASON_FIELDS,
    GpuReading,
    parse_gpu_csv,
)

GPU_QUERY = (*GPU_FIELDS, "utilization.gpu")  # Same fields and order as Gate 2's NvidiaSampler.
HOST_INSTANCE_REFRESH_S = 5.0  # Discovery budget, not a contract/guard parameter.


def nvidia_loop_argv(rules: GuardParameters, *, linux: bool = False) -> tuple[str, ...]:
    """Windows: the registered query. Linux (Amendment 5): the probe's 11 fields, then the named
    reason fields as record-only columns (section 9 items 6, 14, 17)."""
    period_ms = round(rules.gpu_period_s * 1000)
    query = (*LINUX_GPU_FIELDS, *LINUX_REASON_FIELDS) if linux else GPU_QUERY
    return ("nvidia-smi", "--query-gpu=" + ",".join(query), "--format=csv", f"--loop-ms={period_ms}")


# Owner-reviewed before hashing; UNVERIFIED channel sources (see module docstring).
# $OllamaExe is prepended by host_loop_argv; it qualifies is_ollama by executable path,
# never by a similar process name. One JSON line per iteration, flushed explicitly.
HOST_LOOP_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$sha = [System.Security.Cryptography.SHA256]::Create()
function Hash-Text([string]$text) {
    $bytes = [System.Text.Encoding]::UTF8.GetBytes(($text -replace "`r`n", "`n"))
    -join ($sha.ComputeHash($bytes) | ForEach-Object { $_.ToString('x2') })
}
function Get-SchemeGuid {
    $scheme = (& powercfg /getactivescheme) -join ' '
    if ($LASTEXITCODE -ne 0) { throw 'active power scheme query failed' }
    if ($scheme -notmatch '([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})') {
        throw 'active power scheme GUID unreadable'
    }
    return $Matches[1].ToLowerInvariant()
}
$InstanceRefreshSeconds = __HOST_INSTANCE_REFRESH_S__
# Report-only input/foreground diagnostics. Compile once, outside the sampling loop.
# UNVERIFIED startup cost estimate: 0.2-2 s; owner must measure against the 15 s build allowance.
# Microsoft: /windows/win32/api/winuser/nf-winuser-getlastinputinfo
# /windows/win32/api/winuser/nf-winuser-getforegroundwindow and
# /windows/win32/api/winuser/nf-winuser-getwindowthreadprocessid
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch { }
$activityReady = $false
try {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class LedgerOwnerActivity {
    [StructLayout(LayoutKind.Sequential)]
    private struct LASTINPUTINFO { public uint cbSize; public uint dwTime; }
    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetLastInputInfo(ref LASTINPUTINFO info);
    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr window, out uint processId);
    public static double IdleSeconds(uint now, uint last) {
        return unchecked(now - last) / 1000.0;
    }
    public static double? IdleInputSeconds() {
        var info = new LASTINPUTINFO();
        info.cbSize = (uint)Marshal.SizeOf(typeof(LASTINPUTINFO));
        if (!GetLastInputInfo(ref info)) return null;
        return IdleSeconds(unchecked((uint)Environment.TickCount), info.dwTime);
    }
    public static uint? ForegroundPid() {
        IntPtr window = GetForegroundWindow();
        uint processId;
        if (window == IntPtr.Zero || GetWindowThreadProcessId(window, out processId) == 0)
            return null;
        return processId == 0 ? (uint?)null : processId;
    }
}
'@
    $activityReady = $true
} catch { $activityReady = $false }
$timer = [System.Diagnostics.Stopwatch]::StartNew()
$gpuCategory = [System.Diagnostics.PerformanceCounterCategory]::new('GPU Engine')
$gpuCounters = @{}
$cpuCounter = [System.Diagnostics.PerformanceCounter]::new('Processor', '% Processor Time', '_Total', $true)
$cpuPrimed = $false
$nextEnumerationAt = 0.0
$settingsGuid = $null
$settingsHash = $null
try { while ($true) {
    $iterationStarted = $timer.Elapsed.TotalSeconds
    $warming = $false
    $readCounters = $false
    $row = [ordered]@{
        captured_at = (Get-Date).ToString('o'); ac_online = $null; power_scheme_guid = $null
        power_settings_sha256 = $null; free_ram_gib = $null; process_identities = @(); engines = @()
        counters_readable = $false; cpu_utilization_pct = $null; error = $null
        idle_input_s = $null; foreground_process = $null; foreground_non_ascii = $false
    }
    try {
        $battery = Get-CimInstance -Namespace root\wmi -ClassName BatteryStatus | Select-Object -First 1
        if ($null -ne $battery) { $row.ac_online = [bool]$battery.PowerOnline }
        $row.power_scheme_guid = Get-SchemeGuid
        $os = Get-CimInstance Win32_OperatingSystem
        $row.free_ram_gib = [double]$os.FreePhysicalMemory / 1MB
        # One process snapshot. Resolve paths lazily, once per GPU PID rather than every process.
        $processes = @{}
        $paths = @{}
        foreach ($proc in @(Get-Process)) {
            $processes[[int]$proc.Id] = $proc
        }
        if ($activityReady) {
            try { $row.idle_input_s = [LedgerOwnerActivity]::IdleInputSeconds() }
            catch { $row.idle_input_s = $null }
            try {
                $foregroundPid = [LedgerOwnerActivity]::ForegroundPid()
                if ($null -ne $foregroundPid) {
                    $foregroundName = $processes[[int]$foregroundPid].ProcessName
                    if ($foregroundName) {
                        if ($foregroundName -cmatch '^[\x20-\x7E]+$') {
                            $row.foreground_process = $foregroundName
                        } else { $row.foreground_non_ascii = $true }
                    }
                }
            } catch { $row.foreground_process = $null }
        }
        if ($settingsGuid -ne $row.power_scheme_guid -or $null -eq $settingsHash) {
            # Invalidate BEFORE capture: failures/racing scheme changes cannot reuse an old hash.
            $settingsGuid = $null
            $settingsHash = $null
            $settings = (& powercfg /qh SCHEME_CURRENT) -join "`n"
            if ($LASTEXITCODE -ne 0) { throw 'power settings export failed' }
            if ((Get-SchemeGuid) -ne $row.power_scheme_guid) { throw 'scheme changed during settings export' }
            $settingsHash = Hash-Text $settings
            $settingsGuid = $row.power_scheme_guid
            # Never combine the 1.11 s settings export with enumeration/counter reads.
            $warming = $true
        } else {
            if ($iterationStarted -ge $nextEnumerationAt) {
                $names = @($gpuCategory.GetInstanceNames())
                $present = @{}
                foreach ($name in $names) { $present[$name] = $true }
                foreach ($name in @($gpuCounters.Keys)) {
                    if (-not $present.ContainsKey($name)) {
                        $gpuCounters[$name].Counter.Dispose()
                        $gpuCounters.Remove($name)
                    }
                }
                foreach ($name in $names) {
                    if (-not $gpuCounters.ContainsKey($name)) {
                        try {
                            $counter = [System.Diagnostics.PerformanceCounter]::new(
                                'GPU Engine', 'Utilization Percentage', $name, $true)
                        } catch [System.InvalidOperationException] { continue }
                        $gpuCounters[$name] = @{ Counter = $counter; Primed = $false }
                    }
                }
                $nextEnumerationAt = ([math]::Floor($iterationStarted / $InstanceRefreshSeconds) + 1) *
                    $InstanceRefreshSeconds
            }
            $cpuValue = $cpuCounter.NextValue()
            if ($cpuPrimed) { $row.cpu_utilization_pct = [double]$cpuValue }
            else { $cpuPrimed = $true; $warming = $true }
            $readCounters = $true
        }
        $row.power_settings_sha256 = $settingsHash
        $engines = @{}
        # A settings-refresh iteration does no counter work (including GPU reads).
        if ($readCounters) {
            # CPU's first read also primes the GPU counters; suppress that initial JSON sample.
            foreach ($name in @($gpuCounters.Keys)) {
                $entry = $gpuCounters[$name]
                try { $value = $entry.Counter.NextValue() }
                catch [System.InvalidOperationException] {
                    # The instance vanished after enumeration. Retire it, without failing the row.
                    $entry.Counter.Dispose()
                    $gpuCounters.Remove($name)
                    continue
                }
                if (-not $entry.Primed) { $entry.Primed = $true; continue }
                if ($name -notmatch 'pid_(\d+)_.*engtype_(.+)$') { continue }
                $procId = [int]$Matches[1]; $engine = $Matches[2]
                if (-not $paths.ContainsKey($procId)) {
                    $path = $null
                    $proc = $processes[$procId]
                    try {
                        $rawPath = $proc.Path
                        if ($rawPath) { $path = $rawPath.ToLowerInvariant() }
                    } catch { }
                    $paths[$procId] = $path
                }
                $path = $paths[$procId]
                $identity = "unresolved-pid:$procId"
                if ($path) { $identity = $path }
                $key = "$identity|$engine"
                if (-not $engines.ContainsKey($key)) {
                    $engines[$key] = [ordered]@{ identity = $identity; engine = $engine; utilization_pct = 0.0
                        is_ollama = [bool]($path -and $path -ieq $OllamaExe) }
                }
                $sum = $engines[$key].utilization_pct + [double]$value
                $engines[$key].utilization_pct = [math]::Min(100.0, $sum)
            }
        }
        $row.engines = @($engines.Values)
        $row.process_identities = @($engines.Values | ForEach-Object { $_.identity } | Sort-Object -Unique)
        $row.counters_readable = -not $warming
    } catch { $row.error = $_.Exception.Message }
    if (-not $warming -or $null -ne $row.error) {
        [Console]::Out.WriteLine(($row | ConvertTo-Json -Compress -Depth 5))
        [Console]::Out.Flush()
    }
    $remaining = 1.0 - ($timer.Elapsed.TotalSeconds - $iterationStarted)
    if ($remaining -gt 0) { Start-Sleep -Milliseconds ([int][math]::Ceiling(1000 * $remaining)) }
} } finally {
    foreach ($entry in $gpuCounters.Values) { $entry.Counter.Dispose() }
    $cpuCounter.Dispose()
    $sha.Dispose()
}
""".replace("__HOST_INSTANCE_REFRESH_S__", str(HOST_INSTANCE_REFRESH_S))


def host_loop_argv(ollama_exe: str) -> tuple[str, ...]:
    literal = "'" + ollama_exe.replace("'", "''") + "'"
    script = f"$OllamaExe = {literal}\n{HOST_LOOP_SCRIPT}"
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return ("powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded)


def _popen(argv: tuple[str, ...]) -> subprocess.Popen:
    """Only explicit start() launches a process; no shell, line-buffered text stdout."""
    return subprocess.Popen(  # noqa: S603 - fixed argument vectors, no shell.
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="strict",
        bufsize=1,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


class GpuLineParser:
    """One CSV header, then rows; every row is parsed by Gate 2's parse_gpu_csv."""

    def __init__(self):
        self.header: str | None = None

    def __call__(self, line: str, received_at: float) -> tuple[GpuSample, GpuReading] | None:
        text = line.strip("\r\n").lstrip("﻿")
        if not text.strip():
            return None
        if text.startswith("timestamp,"):
            if self.header is not None and text != self.header:
                raise InvalidMeasurement("gpu_header_changed")
            self.header = text
            return None
        if self.header is None:
            raise InvalidMeasurement("gpu_row_before_header")
        rows = parse_gpu_csv(self.header + "\n" + text)
        if len(rows) != 1:
            raise InvalidMeasurement("gpu_device_or_sample_ambiguous")
        r = rows[0]
        # Missing fields stay None, so the accepted core reports them as unreadable.
        sample = GpuSample(
            received_at,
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
        return sample, r


HOST_KEYS = frozenset(
    {
        "captured_at",
        "ac_online",
        "power_scheme_guid",
        "power_settings_sha256",
        "free_ram_gib",
        "process_identities",
        "engines",
        "counters_readable",
        "cpu_utilization_pct",
        "error",
    }
)
ACTIVITY_KEYS = frozenset({"idle_input_s", "foreground_process", "foreground_non_ascii"})


def parse_host_line(line: str, received_at: float) -> tuple[HostSample, dict] | None:
    """Fixed guard keys plus optional report-only activity keys; accept retained older journals.

    Optional fields never enter HostSample/core decisions; malformed diagnostics become null.
    """
    if not line.strip():
        return None
    raw = strict_json(line)
    if not HOST_KEYS <= set(raw) <= HOST_KEYS | ACTIVITY_KEYS:
        raise InvalidMeasurement("host_line_shape_unreadable")
    idle, foreground = raw.get("idle_input_s"), raw.get("foreground_process")
    raw["idle_input_s"] = idle if type(idle) in (int, float) and math.isfinite(idle) and idle >= 0 else None
    unsafe_name = (
        isinstance(foreground, str) and bool(foreground) and re.fullmatch(r"[\x20-\x7E]+", foreground) is None
    )
    raw["foreground_non_ascii"] = raw.get("foreground_non_ascii") is True or unsafe_name
    raw["foreground_process"] = (
        foreground if isinstance(foreground, str) and foreground and not raw["foreground_non_ascii"] else None
    )
    identities, engines = raw["process_identities"], raw["engines"]
    if not isinstance(identities, list) or not isinstance(engines, list):
        raise InvalidMeasurement("host_line_shape_unreadable")
    activities = []
    for engine in engines:
        if not isinstance(engine, dict) or set(engine) != {
            "identity",
            "engine",
            "utilization_pct",
            "is_ollama",
        }:
            raise InvalidMeasurement("host_engine_unreadable")
        activities.append(EngineActivity(**engine))
    readable = raw["counters_readable"] is True and raw["error"] is None
    sample = HostSample(
        received_at,
        raw["ac_online"],
        raw["power_scheme_guid"],
        raw["power_settings_sha256"],
        raw["free_ram_gib"],
        tuple(identities),
        tuple(activities),
        readable,
        raw["cpu_utilization_pct"],
    )
    return sample, raw


def activity_summary(host: LoopReader, phases: dict[str, tuple[float, float] | None]) -> dict:
    """Receipt-aligned diagnostics only. Missing observations never establish absence of input.

    Input ticks are session-specific and modular over 2**32 ms; SendInput/nonmonotonic last-input
    ticks and sampling/receipt lag can make this heuristic imperfect. Never invalidate on it.
    """
    with host._lock:
        observations = [(s.timestamp, d) for s, d in zip(host.samples, host.details, strict=True)]
    summary = {}
    for name, window in phases.items():
        rows = [(t, d) for t, d in observations if window is not None and window[0] <= t <= window[1]]
        idle = [(t, d["idle_input_s"]) for t, d in rows if d.get("idle_input_s") is not None]
        summary[name] = {
            "owner_input_detected": any(value < t - window[0] for t, value in idle),
            "min_idle_input_s": min((value for _, value in idle), default=None),
            "foreground_processes": sorted(
                {d["foreground_process"] for _, d in rows if d.get("foreground_process")}
            ),
            "samples": len(rows),
            "samples_with_idle_input": len(idle),
        }
    return summary


@dataclass(frozen=True, slots=True)
class LineRecord:
    received_at: float
    line: str


class LoopReader:
    """One long-running line process for one channel; exit, stall or silence latches exit 2.

    `feed` is the single parse path, used by the reader thread for a real process
    and by the dry-run simulator. `check` evaluates liveness against the clock.
    """

    def __init__(
        self,
        name: str,
        argv: tuple[str, ...],
        parse_line: Callable,
        *,
        max_gap_s: float,
        startup_s: float,
        clock: Callable[[], float] = time.perf_counter,
        popen: Callable = _popen,
        journal: JsonlJournal | None = None,
    ):
        self.name, self.argv, self.parse_line = name, argv, parse_line
        self.max_gap_s, self.startup_s = max_gap_s, startup_s
        self.clock, self.popen, self.journal = clock, popen, journal
        self.samples: list = []
        self.details: list = []
        self.lines: list[LineRecord] = []
        self.failure: tuple[str, float] | None = None
        self.started_at: float | None = None
        self.last_sample_at: float | None = None
        self.process = None
        self._thread: threading.Thread | None = None
        self._stopping = False
        self._lock = threading.Lock()

    def _fail(self, reason: str, at: float | None = None) -> None:
        with self._lock:
            if self.failure is None:
                self.failure = (f"{self.name}_{reason}", self.clock() if at is None else at)
                if self.journal:
                    self.journal.write(
                        {"kind": "loop_failure", "channel": self.name, "reason": self.failure[0]}
                    )

    def start(self, *, spawn: bool = True) -> LoopReader:
        self.started_at = self.clock()
        if spawn:
            try:
                self.process = self.popen(self.argv)
            except (OSError, ValueError) as exc:
                self._fail("start_failed")
                if self.journal:
                    self.journal.write({"kind": "loop_start_error", "channel": self.name, "error": repr(exc)})
                return self
            self._thread = threading.Thread(target=self._read, name=f"perf-{self.name}", daemon=True)
            self._thread.start()
        return self

    def _read(self) -> None:
        try:
            for line in self.process.stdout:
                self.feed(line, self.clock())
        except (OSError, ValueError, UnicodeError):
            if not self._stopping:
                self._fail("unreadable")
        if not self._stopping:
            self._fail("exited")  # EOF while the run still needs this channel.

    def feed(self, line: str, received_at: float) -> None:
        with self._lock:
            self.lines.append(LineRecord(received_at, line))
        if self.journal:
            self.journal.write(
                {"kind": "loop_line", "channel": self.name, "received_at": received_at, "line": line}
            )
        try:
            parsed = self.parse_line(line, received_at)
        except (InvalidMeasurement, TypeError, ValueError):
            self._fail("unreadable", received_at)
            return
        if parsed is None:
            return
        sample, detail = parsed
        with self._lock:
            if self.last_sample_at is not None and not received_at > self.last_sample_at:
                self.failure = self.failure or (f"{self.name}_clock_unordered", received_at)
            self.samples.append(sample)
            self.details.append(detail)
            self.last_sample_at = received_at

    def check(self, now: float | None = None) -> str | None:
        """Latch and return the first failure; None while the channel is live and current."""
        now = self.clock() if now is None else now
        if self.failure is None and not self._stopping:
            if self.process is not None and self.process.poll() is not None:
                self._fail("exited", now)
            elif self.started_at is None or not math.isfinite(now):
                self._fail("unreadable", now)
            elif self.last_sample_at is None:
                if now - self.started_at > self.startup_s:
                    self._fail("silent", now)
            elif now - self.last_sample_at > self.max_gap_s:
                self._fail("stalled", now)
        return None if self.failure is None else self.failure[0]

    def snapshot(self) -> list:
        with self._lock:
            return list(self.samples)

    def stop(self, *, timeout_s: float = 5.0) -> None:
        self._stopping = True
        process = self.process
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=timeout_s)
        if self._thread is not None:
            self._thread.join(timeout=timeout_s)


class PeriodicSampler:
    """Residency at the host cadence through Gate 2's capture_residency; same liveness rules."""

    def __init__(
        self,
        name: str,
        capture: Callable,
        *,
        period_s: float,
        max_gap_s: float,
        startup_s: float,
        clock: Callable[[], float] = time.perf_counter,
        sleep: Callable[[float], None] = time.sleep,
        journal: JsonlJournal | None = None,
    ):
        self.name, self.capture = name, capture
        self.period_s, self.max_gap_s, self.startup_s = period_s, max_gap_s, startup_s
        self.clock, self.sleep, self.journal = clock, sleep, journal
        self.samples: list[ResidencySample] = []
        self.captures: list = []
        self.failure: tuple[str, float] | None = None
        self.started_at: float | None = None
        self.last_sample_at: float | None = None
        self._thread: threading.Thread | None = None
        self._stopping = False
        self._lock = threading.Lock()

    def start(self, *, spawn: bool = True) -> PeriodicSampler:
        self.started_at = self.clock()
        if spawn:
            self._thread = threading.Thread(target=self._loop, name=f"perf-{self.name}", daemon=True)
            self._thread.start()
        return self

    def _loop(self) -> None:
        try:
            while not self._stopping:
                began = self.clock()
                self.capture_once()
                remaining = self.period_s - (self.clock() - began)
                if remaining > 0 and not self._stopping:
                    self.sleep(remaining)
        except Exception as exc:  # noqa: BLE001 - any sampler crash must latch exit 2, then stop.
            with self._lock:
                self.failure = self.failure or (f"{self.name}_died", self.clock())
            if self.journal:
                self.journal.write({"kind": "loop_failure", "channel": self.name, "error": repr(exc)})

    def capture_once(self) -> None:
        capture = self.capture()
        sample = capture.as_sample()
        with self._lock:
            self.captures.append(capture)
            self.samples.append(sample)
            self.last_sample_at = sample.timestamp

    def check(self, now: float | None = None) -> str | None:
        now = self.clock() if now is None else now
        with self._lock:
            if self.failure is None and not self._stopping and self.started_at is not None:
                if self._thread is not None and not self._thread.is_alive():
                    self.failure = (f"{self.name}_died", now)
                elif self.last_sample_at is None:
                    if now - self.started_at > self.startup_s:
                        self.failure = (f"{self.name}_silent", now)
                elif now - self.last_sample_at > self.max_gap_s:
                    self.failure = (f"{self.name}_stalled", now)
        return None if self.failure is None else self.failure[0]

    def snapshot(self) -> list[ResidencySample]:
        with self._lock:
            return list(self.samples)

    def stop(self, *, timeout_s: float = 10.0) -> None:
        self._stopping = True
        if self._thread is not None:
            self._thread.join(timeout=timeout_s)


SMOKE_LABEL = "FAKE-LABELLED SMOKE TEST - real nvidia-smi loop, NO inference, NOT scored - NOT EVIDENCE"
HOST_SMOKE_LABEL = (
    "FAKE-LABELLED SMOKE TEST - real Windows host loop, NO inference, NOT scored - NOT EVIDENCE"
)


def _source_time(text: object) -> datetime | None:
    try:
        return datetime.strptime(text, "%Y/%m/%d %H:%M:%S.%f")
    except (TypeError, ValueError):
        return None


def smoke_report(
    reader: LoopReader, *, started_at: float, ended_at: float, period_s: float, max_gap_s: float
) -> dict:
    """Liveness of one loop process. nvidia-smi's own row timestamps are DIAGNOSTIC ONLY here: they
    tell a block-buffered pipe (rows produced every period, delivered in bursts) from a paused
    nvidia-smi. They are never converted to perf_counter and never used by any scored run."""
    times = [s.timestamp for s in reader.samples]
    sources = [_source_time(d.source_timestamp) for d in reader.details]
    gaps = [
        (b - a, (s2 - s1).total_seconds() if s1 and s2 else None)
        for a, b, s1, s2 in zip(times, times[1:], sources, sources[1:], strict=False)
    ]
    late = [(receipt, source) for receipt, source in gaps if receipt > max_gap_s]
    buffered = [
        (receipt, source) for receipt, source in late if source is not None and source <= 2 * period_s
    ]
    tail = ended_at - times[-1] if times else ended_at - started_at
    failure = reader.failure[0] if reader.failure else None
    if failure is None and times and tail > max_gap_s:
        failure = f"{reader.name}_stalled"
    if not times:
        verdict = "SILENT"
    elif buffered:
        verdict = "BUFFERED_DELIVERY"  # A false stall from pipe buffering: runners would exit 2.
    elif failure and not failure.endswith("_stalled"):
        verdict = "FAILED"
    elif failure or late:
        verdict = "STALL"
    else:
        verdict = "OK"
    return {
        "samples": len(times),
        "first_sample_after_s": times[0] - started_at if times else None,
        "max_receipt_gap_s": max((receipt for receipt, _ in gaps), default=None),
        "tail_gap_s": tail,
        "max_source_gap_s": max((source for _, source in gaps if source is not None), default=None),
        "gaps_over_max": len(late),
        "buffered_gaps": len(buffered),
        "registered_max_gap_s": max_gap_s,
        "failure": failure,
        "verdict": verdict,
        "exit_code": 0 if verdict == "OK" else 2,
    }


def run_gpu_smoke(
    seconds: float,
    rules: GuardParameters,
    *,
    reader: LoopReader | None = None,
    spawn: bool = True,
    clock: Callable[[], float] = time.perf_counter,
    sleep: Callable[[float], None] = time.sleep,
    popen: Callable = _popen,
    journal: JsonlJournal | None = None,
    startup_s: float = 15.0,
    linux: bool = False,
) -> dict:
    """The GPU loop reader alone for `seconds`: no Ollama, no inference, nothing scored."""
    reader = reader or LoopReader(
        "gpu",
        nvidia_loop_argv(rules, linux=linux),
        GpuLineParser(),
        max_gap_s=rules.max_gpu_gap_s,
        startup_s=startup_s,
        clock=clock,
        popen=popen,
        journal=journal,
    )
    reader.start(spawn=spawn)
    started = reader.started_at
    try:
        while clock() - started < seconds:
            reason = reader.check()
            if reason is not None and reason.endswith(("_exited", "_start_failed")):
                break
            sleep(rules.gpu_period_s)
        reader.check()
        ended = clock()
    finally:
        reader.stop()
    report = smoke_report(
        reader, started_at=started, ended_at=ended, period_s=rules.gpu_period_s, max_gap_s=rules.max_gpu_gap_s
    )
    if linux:  # Amendment 5 4.12: named fields vs raw mask, and the enforced limit seen (report only).
        from ledger.perf_linux_setup import named_reason_agreement  # noqa: PLC0415

        report["named_reason_agreement"] = named_reason_agreement(reader.details)
        report["enforced_power_limit_w"] = sorted(
            {d.enforced_power_limit_w for d in reader.details if d.enforced_power_limit_w is not None}
        )
    return report


def host_smoke_report(reader: LoopReader, *, started_at: float, ended_at: float, max_gap_s: float) -> dict:
    """Receipt cadence and channel readability only; no guard scoring or contract comparison."""
    samples = [s for s in reader.samples if started_at <= s.timestamp <= ended_at]
    times = [s.timestamp for s in samples]
    gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
    tail = ended_at - times[-1] if times else ended_at - started_at
    unreadable = 0
    for sample in samples:
        numbers = (sample.free_ram_gib, sample.cpu_utilization_pct)
        readable = (
            sample.counters_readable is True
            and type(sample.ac_online) is bool
            and isinstance(sample.power_scheme_guid, str)
            and re.fullmatch(
                r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", sample.power_scheme_guid
            )
            and isinstance(sample.power_settings_sha256, str)
            and re.fullmatch(r"[0-9a-f]{64}", sample.power_settings_sha256)
            and all(type(n) in (int, float) and math.isfinite(n) and n >= 0 for n in numbers)
            and sample.cpu_utilization_pct <= 100
        )
        unreadable += not readable
    failure = reader.failure[0] if reader.failure else None
    if failure is None:
        if unreadable:
            failure = "host_channels_unreadable"
        elif times and (tail > max_gap_s or any(g > max_gap_s for g in gaps)):
            failure = "host_stalled"
        elif len(times) < 2:
            failure = "host_silent" if not times else "host_insufficient_samples"
    verdict = (
        "SILENT" if not times else "STALL" if failure == "host_stalled" else "FAILED" if failure else "OK"
    )
    return {
        "samples": len(times),
        "first_sample_after_s": times[0] - started_at if times else None,
        "max_receipt_gap_s": max(gaps, default=None),
        "tail_gap_s": tail,
        "gaps_over_max": sum(g > max_gap_s for g in gaps),
        "registered_max_gap_s": max_gap_s,
        "unreadable_samples": unreadable,
        "failure": failure,
        "verdict": verdict,
        "exit_code": 0 if verdict == "OK" else 2,
    }


def run_host_smoke(
    seconds: float,
    rules: GuardParameters,
    *,
    ollama_exe: str,
    reader: LoopReader | None = None,
    spawn: bool = True,
    clock: Callable[[], float] = time.perf_counter,
    sleep: Callable[[float], None] = time.sleep,
    popen: Callable = _popen,
    journal: JsonlJournal | None = None,
    startup_s: float = 15.0,
) -> dict:
    """Only the real host loop; ollama_exe classifies process paths and is never executed."""
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("host-smoke seconds must be finite and positive")
    reader = reader or LoopReader(
        "host",
        host_loop_argv(ollama_exe),
        parse_host_line,
        max_gap_s=rules.max_host_gap_s,
        startup_s=startup_s,
        clock=clock,
        popen=popen,
        journal=journal,
    )
    reader.start(spawn=spawn)
    started = reader.started_at
    try:
        while clock() - started < seconds:
            reason = reader.check()
            if reason is not None and reason.endswith(("_exited", "_start_failed")):
                break
            sleep(max(0.0, min(rules.host_period_s / 4, seconds - (clock() - started))))
        reader.check()
        ended = clock()
    finally:
        reader.stop()
    return host_smoke_report(reader, started_at=started, ended_at=ended, max_gap_s=rules.max_host_gap_s)


class Telemetry:
    """The run's three channels; any latched channel failure makes the run exit 2."""

    def __init__(
        self,
        gpu: LoopReader,
        host: LoopReader,
        residency: PeriodicSampler,
        processes: LoopReader | None = None,
    ):
        """`processes` is the Linux pmon channel (Amendment 5 4.9); Windows runs have none."""
        self.gpu, self.host, self.residency, self.processes = gpu, host, residency, processes
        self.channels = (gpu, host, residency) if processes is None else (gpu, host, residency, processes)
        self.ended_at: float | None = None

    def start(self, *, spawn: bool = True) -> Telemetry:
        self.ended_at = None
        for channel in self.channels:
            channel.start(spawn=spawn)
        return self

    def check(self) -> list[str]:
        return [reason for channel in self.channels if (reason := channel.check()) is not None]

    def ready(self) -> bool:
        return all(channel.last_sample_at is not None for channel in self.channels)

    def stop(self) -> None:
        # Freeze the observation end before process termination and thread joins inflate tail gaps.
        self.ended_at = self.gpu.clock()
        for channel in self.channels:
            channel.stop()

    def record(self) -> dict:
        """Report only; p95 uses linear interpolation over successive receipt periods.

        Initial and tail gaps are separate from inter-sample periods, never hidden in the mean.
        Residency timestamps are capture completion times, not request start times.
        """
        ended = self.ended_at if self.ended_at is not None else self.gpu.clock()

        def cadence(channel):
            times = [s.timestamp for s in channel.snapshot() if s.timestamp <= ended]
            periods = [b - a for a, b in zip(times, times[1:], strict=False)]
            p95 = (
                statistics.quantiles(periods, n=100, method="inclusive")[94]
                if len(periods) >= 2
                else periods[0]
                if periods
                else None
            )
            return {
                "samples": len(times),
                "first_sample_after_s": times[0] - channel.started_at if times else None,
                "max_receipt_gap_s": max(periods, default=None),
                "p95_period_s": p95,
                "mean_period_s": statistics.fmean(periods) if periods else None,
                "tail_gap_s": ended - (times[-1] if times else channel.started_at)
                if channel.started_at is not None
                else None,
            }

        return {
            channel.name: {
                "failure": channel.failure,
                "started_at": channel.started_at,
                "last_sample_at": channel.last_sample_at,
                **cadence(channel),
            }
            for channel in self.channels
        }
