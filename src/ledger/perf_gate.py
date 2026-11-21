"""Pure performance arithmetic, guards and whole-run decision (Run 8B Gate 1).

Source: docs/results/perf-gate-preregistration.md sections 2--5, Amendment 3,
and ADR-022, approved text 5892565. No clocks, files, processes, HTTP or DB I/O.
Input records must be collected/identity-checked by Gate 2; fake inputs are
correctness tests only, never L8/L9/L10 evidence.

Ollama counter/duration units are verified in the tagged API documentation:
https://github.com/ollama/ollama/blob/v0.35.1/docs/api.md
Physical CUDA observability, API-to-CLI residency normalization, and timing
alignment remain UNVERIFIED; an explicit qualified contract is required.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from statistics import mean, median, stdev

from ledger.perf_contract import PLATFORM_LINUX, GuardParameters, PerfContract, readable_text

ATTEMPTS = 3
REQUESTS_PER_ATTEMPT = 12
MIN_PASSES = 2
BASELINE_ATTEMPTS = 30
RETENTION = Fraction(95, 100)
NS_PER_SECOND = 1_000_000_000


class InvalidMeasurement(ValueError):
    """Invalid/incomplete evidence, never a measured regression."""


def _finite(value: object) -> float:
    if type(value) not in (int, float):
        raise InvalidMeasurement("expected finite numeric evidence")
    try:
        value = float(value)
    except (OverflowError, ValueError) as exc:
        raise InvalidMeasurement("numeric evidence overflows") from exc
    if not math.isfinite(value):
        raise InvalidMeasurement("nonfinite numeric evidence")
    return value


def _count(value: object, *, zero_allowed: bool = False) -> int:
    if type(value) is not int or value < (0 if zero_allowed else 1):
        raise InvalidMeasurement("expected integer count/duration")
    _finite(value)
    return value


def _ratio(count: object, duration: object) -> Fraction:
    result = Fraction(_count(count) * NS_PER_SECOND, _count(duration))
    try:
        rate = float(result)
    except OverflowError as exc:
        raise InvalidMeasurement("decode rate overflows") from exc
    if _finite(rate) <= 0:
        raise InvalidMeasurement("invalid decode rate")
    return result


def decode_rate(eval_count: object, eval_duration_ns: object) -> float:
    return float(_ratio(eval_count, eval_duration_ns))


def _attempt_ratio(records: Sequence[DecodeRecord]) -> Fraction:
    if not records:
        raise InvalidMeasurement("empty attempt")
    count = duration = 0
    for record in records:
        if not isinstance(record, DecodeRecord):
            raise InvalidMeasurement("invalid request record")
        _ratio(record.eval_count, record.eval_duration_ns)
        count += record.eval_count
        duration += record.eval_duration_ns
    return _ratio(count, duration)


def aggregate_attempt(records: Sequence[DecodeRecord]) -> float:
    return float(_attempt_ratio(records))


def _passes_baseline(ratio: Fraction, baseline: object) -> bool:
    if _finite(baseline) <= 0:
        raise InvalidMeasurement("baseline must be positive")
    # Decimal contract B and integer server durations have an exact boundary;
    # no floating-point epsilon may turn a below-threshold request into a pass.
    return ratio >= Fraction(str(baseline)) * RETENTION


def attempt_passes(records: Sequence[DecodeRecord], baseline: float) -> bool:
    return _passes_baseline(_attempt_ratio(records), baseline)


def baseline_rate(attempt_rates: Sequence[float]) -> float:
    """Registered median of thirty rates; acceptance/promotion is not inferred here."""
    if len(attempt_rates) != BASELINE_ATTEMPTS:
        raise InvalidMeasurement("baseline needs thirty valid L8 attempt rates")
    values = tuple(_finite(v) for v in attempt_rates)
    if min(values) <= 0:
        raise InvalidMeasurement("nonpositive baseline input")
    return float(median(Fraction(str(v)) for v in values))


def sample_cv_pct(values: Sequence[float]) -> float:
    values = tuple(_finite(v) for v in values)
    if len(values) < 2 or min(values) <= 0:
        raise InvalidMeasurement("sample CV needs at least two positive values")
    # statistics.mean uses exact sums, avoiding overflow of finite inputs.
    return _finite(stdev(values) / mean(values) * 100)


def prefill_rate(total: object, cached: object, duration_ns: object) -> float | None:
    """Report-only; runtime cached-count semantics remain UNVERIFIED until calibration."""
    try:
        total = _count(total)
        cached = _count(cached, zero_allowed=True)
        duration = _count(duration_ns)
        if cached >= total:
            return None
        return decode_rate(total - cached, duration)
    except InvalidMeasurement:
        return None


@dataclass(frozen=True, slots=True)
class DecodeRecord:
    prompt_id: str
    eval_count: object
    eval_duration_ns: object
    started_at: float
    ended_at: float
    done: bool = True
    phase: str = "steady"
    decode_started_at: float | None = None
    decode_ended_at: float | None = None


@dataclass(frozen=True, slots=True)
class EngineActivity:
    identity: str
    engine: str
    utilization_pct: object
    # Collector must qualify the server PID, not guess from a similar name.
    is_ollama: bool = False


@dataclass(frozen=True, slots=True)
class GpuSample:
    timestamp: float
    pstate: object
    sm_clock_mhz: object
    memory_clock_mhz: object
    temperature_c: object
    throttle_bits: object
    utilization_pct: object
    memory_used_mib: object
    power_draw_w: object = None  # RECORD ONLY, including unavailable values.
    # Amendment 5 4.5 rule 3 (O5): a guard channel on Linux, 60.00 W in every sample; None on Windows.
    enforced_power_limit_w: object = None


@dataclass(frozen=True, slots=True)
class HostSample:
    timestamp: float
    ac_online: object
    power_scheme_guid: object
    power_settings_sha256: object
    free_ram_gib: object
    process_identities: tuple[str, ...]
    engines: tuple[EngineActivity, ...]
    counters_readable: object
    cpu_utilization_pct: object = None  # RECORD ONLY; no CPU-load threshold.
    # Amendment 5 4.5 and section 9 item 16: on Linux every host sample must show the registered
    # `nvidia-powerd` state (inactive). The per-sample source is the Linux host sampler (Run 9 5B).
    nvidia_powerd_state: object = None


@dataclass(frozen=True, slots=True)
class Hardware:
    gpu_name: object
    driver_version: object
    gpu_memory_mib: object
    power_default_limit_w: object
    power_max_limit_w: object
    performance_mode: object


@dataclass(frozen=True, slots=True)
class ResidencySample:
    timestamp: float
    processor_split: object
    model_size: object


@dataclass(frozen=True, slots=True)
class ProcessSample:
    """One `nvidia-smi pmon` row (Amendment 5 4.9), stamped at receipt like every channel.

    `tick` is pmon's own `YYYYMMDD HH:MM:SS` stamp (rows of one pmon sample share it). `sm_pct` is
    None where pmon printed `-`: not zero and not busy. `is_ollama` is True when `/proc/<pid>/cgroup`
    names `ollama.service` (4.8), False when it is readable and does not, None when unreadable.
    """

    timestamp: float
    tick: object
    pid: object
    type: object
    command: object
    sm_pct: object
    fb_mib: object
    is_ollama: object


@dataclass(frozen=True, slots=True)
class RunEvidence:
    contract_sha256: str
    hardware: Hardware
    monitor_start: float
    monitor_end: float
    load_started_at: float
    cold_completed_at: float
    preload_model_absent: object
    preload_memory_mib: object
    owner_no_competing_jobs: object
    warmup: tuple[DecodeRecord, ...]
    attempts: tuple[tuple[DecodeRecord, ...], ...]
    gpu: tuple[GpuSample, ...]
    host: tuple[HostSample, ...]
    residency: tuple[ResidencySample, ...]
    # Linux only (Amendment 5 4.9): the pmon channel. Empty for Windows evidence and older documents.
    processes: tuple[ProcessSample, ...] = ()


@dataclass(frozen=True, slots=True)
class WarmupResult:
    stable: bool
    count: int
    issues: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PerfDecision:
    exit_code: int
    state: str
    reasons: tuple[str, ...]
    signals: tuple[str, ...]
    attempt_rates: tuple[float | None, ...]
    attempt_passes: tuple[bool | None, ...]
    run_median_rate: float | None
    decode_regressed: bool | None


def gap_issues(
    timestamps: Sequence[float],
    start: float,
    end: float,
    *,
    max_gap_s: float,
    delayed_threshold_s: float | None = None,
    max_delayed_fraction: float | None = None,
) -> tuple[str, ...]:
    """Include uncovered start/end boundaries; count entire delayed intervals, not just excess.

    Boundary accounting is conservative: silently missing a trace prefix/suffix
    cannot make coverage look complete. No data sorting that could hide disorder.
    """
    try:
        start, end = _finite(start), _finite(end)
        times = tuple(_finite(t) for t in timestamps)
        if end <= start or not times:
            return ("samples_missing",)
        if times[0] < start or times[-1] > end or any(b <= a for a, b in zip(times, times[1:], strict=False)):
            return ("samples_unordered",)
        intervals = tuple(b - a for a, b in zip((start, *times), (*times, end), strict=True))
        issues = []
        if max(intervals) > max_gap_s:
            issues.append("max_gap_exceeded")
        if delayed_threshold_s is not None and max_delayed_fraction is not None:
            delayed = math.fsum(d for d in intervals if d > delayed_threshold_s)
            if delayed > max_delayed_fraction * (end - start):
                issues.append("delayed_gap_budget_exceeded")
        return tuple(issues)
    except (InvalidMeasurement, TypeError):
        return ("samples_unreadable",)


def _valid_request(record: DecodeRecord, timeout_s: float) -> None:
    if not isinstance(record, DecodeRecord) or record.done is not True or not readable_text(record.prompt_id):
        raise InvalidMeasurement("request incomplete")
    start, end = _finite(record.started_at), _finite(record.ended_at)
    if end <= start or end - start > timeout_s:
        raise InvalidMeasurement("invalid request interval/timeout")
    _ratio(record.eval_count, record.eval_duration_ns)
    if record.eval_duration_ns / NS_PER_SECOND > end - start:
        raise InvalidMeasurement("server decode exceeds client interval")
    if (record.decode_started_at is None) != (record.decode_ended_at is None):
        raise InvalidMeasurement("partial decode alignment")
    if record.decode_started_at is not None:
        left, right = _finite(record.decode_started_at), _finite(record.decode_ended_at)
        if not start <= left < right <= end:
            raise InvalidMeasurement("decode alignment outside request")


def assess_warmup(
    records: Sequence[DecodeRecord],
    gpu: Sequence[GpuSample],
    cold_completed_at: float,
    rules: GuardParameters,
) -> WarmupResult:
    try:
        cold_completed_at = _finite(cold_completed_at)
        if len(records) > rules.warmup_max_requests:
            return WarmupResult(False, len(records), ("warmup_limit",))
        rates = []
        previous_end = cold_completed_at
        first_stable = None
        for count, record in enumerate(records, 1):
            _valid_request(record, rules.request_timeout_s)
            if record.phase != "warmup" or not previous_end <= record.started_at <= previous_end + 1:
                raise InvalidMeasurement("warmup phase/concurrency/gap invalid")
            previous_end = record.ended_at
            elapsed = record.ended_at - cold_completed_at
            if elapsed > rules.warmup_max_s:
                return WarmupResult(False, count, ("warmup_limit",))
            rates.append(_ratio(record.eval_count, record.eval_duration_ns))
            observed = [
                _finite(s.temperature_c) for s in gpu if record.started_at <= s.timestamp <= record.ended_at
            ]
            if not observed:
                raise InvalidMeasurement("warmup temperature missing")
            if count < rules.warmup_min_requests or elapsed < rules.warmup_min_s:
                continue
            n = rules.warmup_window_requests
            left, right = rates[-2 * n : -n], rates[-n:]
            drift = abs(mean(right) / mean(left) - 1) * 100
            # Pool the GPU samples in each complete three-request window.
            # Half-open intervals avoid counting a shared boundary twice.
            windows = (records[count - 2 * n : count - n], records[count - n : count])
            temperatures = [
                [
                    _finite(s.temperature_c)
                    for s in gpu
                    if window[0].started_at <= s.timestamp < window[-1].ended_at
                ]
                for window in windows
            ]
            if any(not window for window in temperatures):
                raise InvalidMeasurement("warmup window temperature missing")
            temp_drift = abs(median(temperatures[0]) - median(temperatures[1]))
            if (
                max(sample_cv_pct(tuple(map(float, left))), sample_cv_pct(tuple(map(float, right))))
                <= rules.warmup_cv_max_pct
                and drift <= rules.warmup_mean_drift_max_pct
                and temp_drift <= rules.warmup_temperature_drift_max_c
            ):
                first_stable = count
                break
        if first_stable is not None:
            if len(records) != first_stable:
                return WarmupResult(False, first_stable, ("warmup_continued_after_stability",))
            return WarmupResult(True, first_stable)
        return WarmupResult(False, len(records), ("unstable_warmup",))
    except (InvalidMeasurement, TypeError, AttributeError, OverflowError):
        return WarmupResult(False, 0, ("warmup_invalid",))


def _ordered_unique(values: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))


def _hardware_issues(contract: PerfContract, observed: Hardware) -> list[str]:
    if not isinstance(observed, Hardware):
        return ["hardware_unreadable"]
    pairs = (
        (observed.gpu_name, contract.gpu_name),
        (observed.driver_version, contract.driver_version),
        (observed.gpu_memory_mib, contract.gpu_memory_mib),
        (observed.power_default_limit_w, contract.power_default_limit_w),
        (observed.power_max_limit_w, contract.power_max_limit_w),
        (observed.performance_mode, contract.performance_mode),
    )
    return ["hardware_changed"] if any(a != b or type(a) is bool for a, b in pairs) else []


def _host_issues(contract: PerfContract, samples: Sequence[HostSample]) -> list[str]:
    issues = []
    previous_busy: set[tuple[str, str]] = set()
    streaks: dict[tuple[str, str], int] = {}
    for sample in samples:
        if sample.ac_online is not True:
            issues.append("ac_offline")
        if sample.power_scheme_guid != contract.power_scheme_guid:
            issues.append("power_scheme_changed")
        if sample.power_settings_sha256 != contract.power_settings_sha256:
            issues.append("power_settings_changed")
        if contract.platform == PLATFORM_LINUX and sample.nvidia_powerd_state != contract.nvidia_powerd_state:
            # Unreadable (None) counts as changed: the state is a required condition, not a hint.
            issues.append("nvidia_powerd_changed")
        try:
            if _finite(sample.free_ram_gib) < contract.guards.min_ram_gib:
                issues.append("ram_below_floor")
        except InvalidMeasurement:
            issues.append("host_telemetry_unreadable")
        if sample.counters_readable is not True:
            issues.append("competing_load_unreadable")
        if any(
            not readable_text(p) or p not in contract.process_allowlist for p in sample.process_identities
        ):
            issues.append("unexpected_gpu_process")
        busy = set()
        for activity in sample.engines:
            if (
                not isinstance(activity, EngineActivity)
                or not readable_text(activity.identity)
                or not readable_text(activity.engine)
                or type(activity.is_ollama) is not bool
            ):
                raise InvalidMeasurement("unreadable engine identity")
            if activity.identity not in contract.process_allowlist:
                issues.append("unexpected_gpu_process")
            util = _finite(activity.utilization_pct)
            if not 0 <= util <= 100:
                raise InvalidMeasurement("invalid engine utilization")
            if not activity.is_ollama and util > contract.guards.busy_threshold_pct:
                busy.add((activity.identity, activity.engine))
        # Successive host polls (nominal 1 s); independent coverage bounds
        # validate jitter/gaps. This does not claim foreign CUDA observability.
        streaks = {key: streaks.get(key, 0) + 1 if key in previous_busy else 1 for key in busy}
        if any(n >= contract.guards.busy_consecutive_samples for n in streaks.values()):
            issues.append("competing_gpu_load")
        previous_busy = busy
    return issues


# Throttle-reason bits (nvidia-smi clocks_event_reasons). Registered: idle 0x1 and SW power cap 0x4
# (prereg:392-397). Amendment 5 4.12 (O1) adds SW thermal slowdown 0x20 on Linux, outside decode
# windows only.
WINDOWS_REASON_MASK = 0x5
SW_THERMAL_SLOWDOWN_BIT = 0x20
LINUX_REASON_MASK = WINDOWS_REASON_MASK | SW_THERMAL_SLOWDOWN_BIT


def enforced_limit_ok(contract: PerfContract, sample: GpuSample) -> bool:
    """Amendment 5 4.5 rule 3 (O5): `enforced.power.limit` equals the 60.00 W default limit.

    nvidia-smi prints two decimals, so the comparison is at two decimals. An unreadable value
    raises: the channel is required on Linux.
    """
    value = sample.enforced_power_limit_w
    if type(value) not in (int, float) or not math.isfinite(value):
        raise InvalidMeasurement("unreadable enforced power limit")
    return round(value, 2) == round(contract.power_default_limit_w, 2)


def _allowed_reason_mask(contract: PerfContract) -> int:
    """Amendment 5 4.12 rule 1: on Linux any bit outside 0x25 invalidates; Windows keeps 0x5."""
    return LINUX_REASON_MASK if contract.platform == PLATFORM_LINUX else WINDOWS_REASON_MASK


def _decode_windows(contract: PerfContract, requests: Sequence[DecodeRecord]) -> list[tuple[float, float]]:
    """The memory-clock guard's windows (gate decode windows), reused by the 4.12 rule 2."""
    windows = []
    for request in requests:
        if request.decode_started_at is None:
            # Exact alignment remains UNVERIFIED; registered fallback
            # excludes the first/last 1 s, never a rate-based filter.
            left = request.started_at + contract.guards.clock_edge_exclusion_s
            right = request.ended_at - contract.guards.clock_edge_exclusion_s
        else:
            left, right = request.decode_started_at, request.decode_ended_at
        windows.append((left, right))
    return windows


def _in_decode_window(contract: PerfContract, timestamp: float, requests: Sequence[DecodeRecord]) -> bool:
    return any(left <= timestamp <= right for left, right in _decode_windows(contract, requests))


def sw_thermal_outside_decode(
    contract: PerfContract, evidence: RunEvidence, requests: Sequence[DecodeRecord]
) -> dict | None:
    """Amendment 5 4.12 rule 3, report-only: SW thermal slowdown samples that do not invalidate.

    Returns None for a Windows contract. Phases: `preload` (before load), `cold` (load to cold
    completion), `request_edge` (inside a warm-up/scored request but outside its decode window),
    `between_requests` (no request in flight) and `after_scoring` (after the last request).
    """
    if contract.platform != PLATFORM_LINUX:
        return None
    windows = _decode_windows(contract, requests)
    spans = [(r.started_at, r.ended_at) for r in requests]
    last_end = max((b for _, b in spans), default=evidence.cold_completed_at)
    phases: dict[str, int] = {}
    temperatures = []
    for sample in evidence.gpu:
        bits = sample.throttle_bits
        if type(bits) is not int or not bits & SW_THERMAL_SLOWDOWN_BIT:
            continue
        t = sample.timestamp
        if any(left <= t <= right for left, right in windows):
            continue
        if t < evidence.load_started_at:
            phase = "preload"
        elif t <= evidence.cold_completed_at:
            phase = "cold"
        elif any(a <= t <= b for a, b in spans):
            phase = "request_edge"
        elif t > last_end:
            phase = "after_scoring"
        else:
            phase = "between_requests"
        phases[phase] = phases.get(phase, 0) + 1
        if isinstance(sample.temperature_c, (int, float)) and math.isfinite(sample.temperature_c):
            temperatures.append(sample.temperature_c)
    return {
        "count": sum(phases.values()),
        "phases": dict(sorted(phases.items())),
        "temperature_min_c": min(temperatures, default=None),
        "temperature_max_c": max(temperatures, default=None),
    }


def _gpu_issues(contract: PerfContract, evidence: RunEvidence, requests: Sequence[DecodeRecord]) -> list[str]:
    issues = []
    if not evidence.gpu:
        return ["gpu_samples_missing"]
    if _finite(evidence.gpu[0].temperature_c) > contract.guards.max_start_temperature_c:
        issues.append("gpu_start_temperature_high")
    for sample in evidence.gpu:
        try:
            if (
                not isinstance(sample.pstate, str)
                or re.fullmatch(r"P\d+", sample.pstate) is None
                or _finite(sample.sm_clock_mhz) <= 0
                or _finite(sample.memory_clock_mhz) <= 0
            ):
                raise InvalidMeasurement("unreadable GPU clocks/state")
            temperature = _finite(sample.temperature_c)
            if temperature > contract.guards.max_temperature_c:
                issues.append("gpu_temperature_high")
            bits = _count(sample.throttle_bits, zero_allowed=True)
            if bits & ~_allowed_reason_mask(contract):
                issues.append("unexpected_throttle_bits")
            memory = _count(sample.memory_used_mib, zero_allowed=True)
            if sample.timestamp < evidence.load_started_at and not (
                contract.guards.preload_memory_min_mib <= memory <= contract.guards.preload_memory_max_mib
            ):
                issues.append("preload_vram_invalid")
            if not 0 <= _finite(sample.utilization_pct) <= 100:
                raise InvalidMeasurement("unreadable GPU utilization")
            if contract.platform == PLATFORM_LINUX and not enforced_limit_ok(contract, sample):
                issues.append("enforced_power_limit_changed")
            if _in_decode_window(contract, sample.timestamp, requests):
                if sample.memory_clock_mhz != contract.guards.memory_clock_mhz:
                    issues.append("memory_clock_changed")
                if contract.platform == PLATFORM_LINUX and bits & SW_THERMAL_SLOWDOWN_BIT:
                    # Amendment 5 4.12 rule 2: SW thermal slowdown inside a decode window invalidates.
                    issues.append("sw_thermal_slowdown_in_decode")
        except InvalidMeasurement:
            issues.append("gpu_telemetry_unreadable")
    return issues


def _idle_issues(
    contract: PerfContract, evidence: RunEvidence, requests: Sequence[DecodeRecord]
) -> list[str]:
    if evidence.load_started_at - evidence.monitor_start < contract.guards.idle_check_s:
        return ["idle_check_incomplete"]
    windows = [(evidence.load_started_at, evidence.cold_completed_at)]
    windows.extend((r.started_at, r.ended_at) for r in requests)
    busy_count = 0
    gpu_index = 0
    for host in evidence.host:
        t = host.timestamp
        if any(a <= t < b for a, b in windows):
            busy_count = 0
            continue
        idle_start = max((b for _, b in windows if b <= t), default=evidence.monitor_start)
        if t - idle_start < contract.guards.idle_settle_s:
            busy_count = 0
            continue
        while gpu_index + 1 < len(evidence.gpu) and evidence.gpu[gpu_index + 1].timestamp <= t:
            gpu_index += 1
        if not evidence.gpu:
            return ["gpu_samples_missing"]
        busy = _finite(evidence.gpu[gpu_index].utilization_pct) > contract.guards.busy_threshold_pct
        busy_count = busy_count + 1 if busy else 0
        if busy_count >= contract.guards.busy_consecutive_samples:
            return ["idle_gpu_load"]
    return []


def _requests(evidence: RunEvidence, contract: PerfContract) -> tuple[DecodeRecord, ...]:
    if len(evidence.attempts) != ATTEMPTS:
        raise InvalidMeasurement("three complete attempts required")
    records = []
    for a, attempt in enumerate(evidence.attempts, 1):
        if len(attempt) != REQUESTS_PER_ATTEMPT:
            raise InvalidMeasurement("twelve requests per attempt required")
        for j, record in enumerate(attempt, 1):
            _valid_request(record, contract.guards.request_timeout_s)
            if record.phase != "steady" or record.prompt_id != f"a{a}-p{j:02d}":
                raise InvalidMeasurement("wrong phase or manifest slot")
            records.append(record)
    if any(b.started_at < a.ended_at for a, b in zip(records, records[1:], strict=False)):
        raise InvalidMeasurement("concurrent or reordered requests")
    if records[-1].ended_at - records[0].started_at <= contract.guards.scored_min_s_exclusive:
        raise InvalidMeasurement("scored interval does not exceed heating span")
    if not evidence.warmup or records[0].started_at < evidence.warmup[-1].ended_at:
        raise InvalidMeasurement("warmup absent or overlaps scored requests")
    if records[0].started_at < evidence.cold_completed_at or records[-1].ended_at > evidence.monitor_end:
        raise InvalidMeasurement("requests outside monitored scoring window")
    return tuple(records)


def _process_issues(contract: PerfContract, evidence: RunEvidence) -> list[str]:
    """Amendment 5 4.9 on the pmon rows; Linux contracts only.

    - Coverage: pmon ticks (one per pmon sample, its first row's receipt time) over the monitored
      span, with the host gap limit (3 s). No rows at all is `processes_samples_missing`.
    - Identity: every row is Ollama by control group, or names an allowlisted process. Anything
      else is `unexpected_gpu_process` (never an automatic allowlist update). A row whose control
      group could not be read is `gpu_process_identity_unreadable` (fail closed; the load-time
      one-row `llama-server` may hit this; TO BE MEASURED at the first owner smoke, 4.8).
    - Busy: a non-Ollama pid with numeric `sm` over the busy threshold in two successive rows of
      that pid is `competing_gpu_load`. `-` is not busy and not zero.
    """
    rules, issues = contract.guards, []
    ticks: list[float] = []
    seen: set = set()
    for row in evidence.processes:
        if row.tick not in seen:
            seen.add(row.tick)
            ticks.append(row.timestamp)
    issues.extend(
        f"processes_{gap}"
        for gap in gap_issues(
            ticks, evidence.monitor_start, evidence.monitor_end, max_gap_s=rules.max_host_gap_s
        )
    )
    streaks: dict[object, int] = {}
    for row in evidence.processes:
        if row.is_ollama is None:
            issues.append("gpu_process_identity_unreadable")
            continue
        if row.is_ollama is not True and (
            not readable_text(row.command) or row.command not in contract.process_allowlist
        ):
            issues.append("unexpected_gpu_process")
        if row.is_ollama is True:
            continue
        busy = type(row.sm_pct) in (int, float) and row.sm_pct > rules.busy_threshold_pct
        streaks[row.pid] = streaks.get(row.pid, 0) + 1 if busy else 0
        if streaks[row.pid] >= rules.busy_consecutive_samples:
            issues.append("competing_gpu_load")
    return issues


def _guard_issues(
    contract: PerfContract, evidence: RunEvidence, requests: Sequence[DecodeRecord]
) -> list[str]:
    rules = contract.guards
    issues = []
    if not contract.bound:
        issues.append("contract_unbound")
    if evidence.contract_sha256 != contract.sha256:
        issues.append("contract_mismatch")
    if (
        contract.concurrency != 1
        or contract.stream is not True
        or contract.raw is not False
        or contract.algorithm_version != "perf-decision/v1"
    ):
        issues.append("unsupported_protocol")
    if evidence.preload_model_absent is not True:
        issues.append("model_not_unloaded")
    try:
        memory = _count(evidence.preload_memory_mib, zero_allowed=True)
        if not rules.preload_memory_min_mib <= memory <= rules.preload_memory_max_mib:
            issues.append("preload_vram_invalid")
    except InvalidMeasurement:
        issues.append("preload_vram_invalid")
    if evidence.owner_no_competing_jobs is not True:
        issues.append("competing_jobs_not_excluded")
    issues.extend(_hardware_issues(contract, evidence.hardware))
    if not (
        _finite(evidence.monitor_start)
        <= _finite(evidence.load_started_at)
        <= _finite(evidence.cold_completed_at)
        <= _finite(evidence.monitor_end)
    ):
        issues.append("phase_order_invalid")
    scored_end = requests[-1].ended_at if requests else evidence.monitor_end
    residency = tuple(
        s for s in evidence.residency if evidence.cold_completed_at <= _finite(s.timestamp) <= scored_end
    )
    for prefix, samples, max_gap, start, end in (
        ("gpu", evidence.gpu, rules.max_gpu_gap_s, evidence.monitor_start, evidence.monitor_end),
        ("host", evidence.host, rules.max_host_gap_s, evidence.monitor_start, evidence.monitor_end),
        ("residency", residency, rules.max_host_gap_s, evidence.cold_completed_at, scored_end),
    ):
        gaps = gap_issues(
            tuple(s.timestamp for s in samples),
            start,
            end,
            max_gap_s=max_gap,
            delayed_threshold_s=rules.delayed_gpu_gap_s if prefix == "gpu" else None,
            max_delayed_fraction=rules.max_delayed_gpu_fraction if prefix == "gpu" else None,
        )
        issues.extend(f"{prefix}_{reason}" for reason in gaps)
    issues.extend(_host_issues(contract, evidence.host))
    if contract.platform == PLATFORM_LINUX:
        issues.extend(_process_issues(contract, evidence))
    issues.extend(_gpu_issues(contract, evidence, (*evidence.warmup, *requests)))
    issues.extend(_idle_issues(contract, evidence, (*evidence.warmup, *requests)))
    issues.extend(assess_warmup(evidence.warmup, evidence.gpu, evidence.cold_completed_at, rules).issues)
    return issues


def evaluate_run(contract: PerfContract, evidence: RunEvidence) -> PerfDecision:
    """Amendment 3 ordering; inspect complete evidence before deciding, no early pass.

    Only Ollama's own reported split/size produces residency_changed. Total
    memory is a separate suspicion signal. L8 baseline acceptance, sessions,
    collectors, database snapshots, scorers and CLI are later gates.
    """
    issues: list[str] = []
    signals: list[str] = []
    rates: list[float | None] = []
    passes: list[bool | None] = []
    try:
        for attempt in evidence.attempts or ():
            try:
                ratio = _attempt_ratio(attempt)
                rates.append(float(ratio))
                passes.append(
                    None
                    if contract.baseline_decode_tps is None
                    else _passes_baseline(ratio, contract.baseline_decode_tps)
                )
            except (InvalidMeasurement, TypeError):
                rates.append(None)
                passes.append(None)
        try:
            requests = _requests(evidence, contract)
        except (InvalidMeasurement, TypeError, AttributeError):
            issues.append("invalid_measurement")
            requests = ()
        try:
            issues.extend(_guard_issues(contract, evidence, requests))
        except (InvalidMeasurement, TypeError, AttributeError, OverflowError, ValueError):
            # Invalid host/GPU data has precedence, but must not suppress
            # readable Ollama and whole-GPU memory signals in the audit result.
            issues.append("invalid_evidence")
        scored_end = requests[-1].ended_at if requests else evidence.monitor_end
        observed_residency = False
        for sample in evidence.residency:
            try:
                timestamp = _finite(sample.timestamp)
            except (InvalidMeasurement, AttributeError):
                issues.append("residency_unreadable")
                continue
            if not evidence.cold_completed_at <= timestamp <= scored_end:
                continue
            observed_residency = True
            if not readable_text(sample.processor_split) or not readable_text(sample.model_size):
                issues.append("residency_unreadable")
            elif contract.expected_residency is not None and (
                sample.processor_split != contract.expected_residency.processor_split
                or sample.model_size != contract.expected_residency.model_size
            ):
                signals.append("residency_changed")
        if not observed_residency:
            issues.append("residency_unreadable")
        if contract.loaded_memory_interval is not None:
            band = contract.loaded_memory_interval
            for sample in evidence.gpu:
                if evidence.cold_completed_at <= sample.timestamp <= scored_end:
                    try:
                        value = _count(sample.memory_used_mib, zero_allowed=True)
                        if not band.min_mib <= value <= band.max_mib:
                            signals.append("vram_envelope_exceeded")
                    except InvalidMeasurement:
                        issues.append("gpu_telemetry_unreadable")
    except (InvalidMeasurement, TypeError, AttributeError, OverflowError, ValueError):
        issues.append("invalid_evidence")
    complete = len(passes) == ATTEMPTS and all(p is not None for p in passes)
    decode_regressed = sum(p is True for p in passes) < MIN_PASSES if complete else None
    run_rate = float(median(rates)) if len(rates) == ATTEMPTS and all(r is not None for r in rates) else None
    if issues:
        code, state, reasons = 2, "error", _ordered_unique(issues)
    elif "residency_changed" in signals:
        code, state, reasons = 1, "regressed", ("residency_changed",)
    elif "vram_envelope_exceeded" in signals:
        code, state, reasons = 2, "error", ("vram_envelope_exceeded",)
    elif decode_regressed is None:
        code, state, reasons = 2, "error", ("invalid_measurement",)
    elif decode_regressed:
        code, state, reasons = 1, "regressed", ("decode_regressed",)
    else:
        code, state, reasons = 0, "passed", ("passed",)
    return PerfDecision(
        code,
        state,
        reasons,
        _ordered_unique(signals),
        tuple(rates),
        tuple(passes),
        run_rate,
        decode_regressed,
    )
