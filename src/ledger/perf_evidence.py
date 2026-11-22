"""JSON boundary and auditable comparisons for performance evidence.

This imports complete owner-collected runs; it never invokes a model or turns
old timings into new inference. Physical provenance/foreign CUDA coverage are
UNVERIFIED. Invented inputs are CORRECTNESS ONLY, not L8/L9/L10 evidence.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, fields
from typing import Any

from ledger.perf_contract import PLATFORM_LINUX, PerfContract, readable_text
from ledger.perf_gate import (
    ATTEMPTS,
    DecodeRecord,
    EngineActivity,
    GpuSample,
    Hardware,
    HostSample,
    InvalidMeasurement,
    PerfDecision,
    ProcessSample,
    ResidencySample,
    RunEvidence,
    _gpu_issues,
    _guard_issues,
    _hardware_issues,
    _host_issues,
    _idle_issues,
    _requests,
    assess_warmup,
    baseline_rate,
    evaluate_run,
    sw_thermal_outside_decode,
)

# A proposal's contract commits to its B provenance document through
# binding_reference, so the contract hash pinned by later runs covers it too.
BASELINE_BINDING_PREFIX = "baseline-provenance:sha256:"
BASELINE_METHOD = "median_of_30_l8_attempt_rates"
# ADR-022 line 174: "L8 uses five sessions × two independent runs".
L8_SESSIONS, L8_RUNS_PER_SESSION = 5, 2
_SHA256_HEX = frozenset("0123456789abcdef")

_EVALUATION_ERRORS = (InvalidMeasurement, ValueError, TypeError, AttributeError, OverflowError)
_GAP_REASONS = (
    "samples_missing",
    "samples_unordered",
    "samples_unreadable",
    "max_gap_exceeded",
    "delayed_gap_budget_exceeded",
)
# Audit-only names for the accepted core's issue codes; no threshold is evaluated
# here. "core" is perf_gate._guard_issues as a whole (it holds the inline checks);
# the other sources are the core helpers it calls, evaluated individually so one
# malformed channel cannot hide another. An unevaluated source gives None, never True.
GUARD_CHECKS = {
    "contract": ("core", ("contract_unbound", "contract_mismatch", "unsupported_protocol")),
    "model_unloaded": ("core", ("model_not_unloaded",)),
    "preload_vram": ("core", ("preload_vram_invalid",)),
    "owner_declaration": ("core", ("competing_jobs_not_excluded",)),
    "phase_order": ("core", ("phase_order_invalid",)),
    "coverage": ("core", tuple(f"{p}_{r}" for p in ("gpu", "host", "residency") for r in _GAP_REASONS)),
    "hardware": ("hardware", ("hardware_changed", "hardware_unreadable")),
    "ac": ("host", ("ac_offline",)),
    "power_scheme": ("host", ("power_scheme_changed", "power_settings_changed")),
    "ram": ("host", ("ram_below_floor", "host_telemetry_unreadable")),
    "competing_load": ("host", ("competing_load_unreadable", "unexpected_gpu_process", "competing_gpu_load")),
    "temperature": ("gpu", ("gpu_start_temperature_high", "gpu_temperature_high")),
    "throttle": ("gpu", ("unexpected_throttle_bits",)),
    "memory_clock": ("gpu", ("memory_clock_changed",)),
    "gpu_telemetry": ("gpu", ("gpu_samples_missing", "gpu_telemetry_unreadable")),
    "idle": ("idle", ("idle_check_incomplete", "idle_gpu_load")),
    "warmup": (
        "warmup",
        ("warmup_limit", "warmup_invalid", "unstable_warmup", "warmup_continued_after_stability"),
    ),
}
# Amendment 5 checks, present in a Linux contract's audit view only (a Windows view is unchanged).
LINUX_GUARD_CHECKS = {
    "sw_thermal_in_decode": ("gpu", ("sw_thermal_slowdown_in_decode",)),  # 4.12 rule 2.
    "enforced_power_limit": ("gpu", ("enforced_power_limit_changed",)),  # 4.5 rule 3 (O5).
    "nvidia_powerd": ("host", ("nvidia_powerd_changed",)),  # 4.5, section 9 item 16.
    # 4.9: pmon identity and coverage (unexpected_gpu_process / competing_gpu_load keep their
    # registered names and already map to `competing_load`).
    "gpu_processes": (
        "core",
        (
            "gpu_process_identity_unreadable",
            *(f"processes_{r}" for r in _GAP_REASONS),
        ),
    ),
}


def canonical_json(value: Any) -> bytes:
    """Finite, UTF-8/PostgreSQL-storable JSON; preserves integer nanoseconds."""
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if depth > 64:  # Encoding safety bound, not a measurement/guard threshold.
            raise ValueError("JSON nesting exceeds 64 levels")
        if item is None or type(item) in (bool, int):
            continue
        if isinstance(item, float):
            if not math.isfinite(item):
                raise ValueError("nonfinite JSON number")
        elif isinstance(item, str):
            if "\x00" in item:
                raise ValueError("JSON text contains NUL")
            item.encode("utf-8")
        elif isinstance(item, dict):
            for key, child in item.items():
                if not isinstance(key, str):
                    raise ValueError("JSON keys must be strings")
                stack.extend(((key, depth + 1), (child, depth + 1)))
        elif isinstance(item, list | tuple):
            stack.extend((child, depth + 1) for child in item)
        else:
            raise ValueError("not a JSON value")
    return json.dumps(
        value, allow_nan=False, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def document_sha256(value: Any) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def _sorted_parameter_runs(modelfile: str) -> str:
    """`modelfile` with each contiguous run of top-level `PARAMETER ` lines in sorted order.

    A line inside a `\"\"\"` block (TEMPLATE, SYSTEM, LICENSE, ...) is never top-level, a line
    holding `\"\"\"` is never sorted, and no line crosses a non-PARAMETER line, so every other
    line keeps its content and position.
    """
    out: list[str] = []
    run: list[str] = []
    quoted = False
    for line in modelfile.split("\n"):
        if not quoted and line.startswith("PARAMETER ") and '"""' not in line:
            run.append(line)
            continue
        out += sorted(run)
        run = []
        out.append(line)
        if line.count('"""') % 2:
            quoted = not quoted
    return "\n".join(out + sorted(run))


def model_export_sha256_of(show: Any) -> str:
    """sha256 of the canonical `/api/show` export with its parameter lines in sorted order.

    Ollama 0.40.16 prints the parameters in an order that can change when the server restarts,
    in two places:
    - the `parameters` field: on 2026-11-22 (Run 9) the same seven lines came back reordered
      after a reboot, so every post-reboot session refused `model_export_changed`
      (run8b-gate4.md:425 had left `/api/show` stability UNVERIFIED; fixed in PR #28);
    - the `PARAMETER` lines of `modelfile`: L8 session 1 attempt
      L8-session1-20261122T110725541774Z refused both runs `model_export_changed` against the
      v2 pin (323b2fce..., observed d75b8814...) on an unchanged model digest (814d45e7...).
      Against the pinned show-v2.json, the show read on 2026-11-22 differed only in
      `modelfile`, whose lines were the same multiset: `PARAMETER top_k 20` and
      `PARAMETER top_p 0.8` had moved from lines 54-55 to 59-60 of the same seven-line run.
    The pin still covers every parameter line and its count in both places; only their order
    is not pinned. Inside `modelfile` only a contiguous run of top-level `PARAMETER ` lines is
    sorted, in place; every other line keeps its content and position, and every other field
    is hashed exactly as returned.
    """
    if isinstance(show, dict):
        if isinstance(show.get("parameters"), str):
            show = {**show, "parameters": "\n".join(sorted(show["parameters"].split("\n")))}
        if isinstance(show.get("modelfile"), str):
            show = {**show, "modelfile": _sorted_parameter_runs(show["modelfile"])}
    return document_sha256(show)


def _object(cls, value):
    if not isinstance(value, dict):
        raise ValueError(f"{cls.__name__} must be an object")
    names = {field.name for field in fields(cls)}
    if set(value) - names:
        raise ValueError(f"unknown {cls.__name__} fields")
    try:
        return cls(**value)
    except TypeError as exc:
        raise ValueError(f"incomplete {cls.__name__}") from exc


def _array(value):
    if not isinstance(value, list | tuple):
        raise ValueError("expected an array")
    return value


def decode_records(value) -> tuple[DecodeRecord, ...]:
    return tuple(_object(DecodeRecord, row) for row in _array(value))


def evidence_from_document(document: dict) -> RunEvidence:
    """Reject unknown structure; leave bad/missing scalar readings visible to guards."""
    if not isinstance(document, dict):
        raise ValueError("evidence must be an object")
    data = dict(document)
    try:
        data["hardware"] = _object(Hardware, data["hardware"])
        data["warmup"] = decode_records(data["warmup"])
        data["attempts"] = tuple(decode_records(a) for a in _array(data["attempts"]))
        data["gpu"] = tuple(_object(GpuSample, row) for row in _array(data["gpu"]))
        hosts = []
        for row in _array(data["host"]):
            row = dict(row)
            row["engines"] = tuple(_object(EngineActivity, e) for e in _array(row["engines"]))
            row["process_identities"] = tuple(_array(row["process_identities"]))
            hosts.append(_object(HostSample, row))
        data["host"] = tuple(hosts)
        data["residency"] = tuple(_object(ResidencySample, row) for row in _array(data["residency"]))
        if "processes" in data:  # Linux evidence (Amendment 5 4.9); absent from older documents.
            data["processes"] = tuple(_object(ProcessSample, row) for row in _array(data["processes"]))
        return _object(RunEvidence, data)
    except (KeyError, TypeError) as exc:
        raise ValueError("incomplete evidence structure") from exc


def _sha256_text(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and set(value) <= _SHA256_HEX


def _rate(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def baseline_provenance_issues(document: object, contract: PerfContract) -> list[str]:
    """Check a proposal's B provenance: structure, the core's B formula and the contract binding.

    L8 acceptance (validity, CV, session spread) is not re-evaluated here; it is
    the owner-run L8 runner's output, referenced by l8_manifest_sha256, and
    human promotion remains the control. The L8 artifacts themselves are not read.
    """
    if not isinstance(document, dict):
        return ["baseline_provenance must be an object"]
    if set(document) != {"method", "registration_commit", "l8_manifest_sha256", "runs"}:
        return ["baseline_provenance needs exactly method, registration_commit, l8_manifest_sha256, runs"]
    issues = []
    if document["method"] != BASELINE_METHOD:
        issues.append(f"baseline_provenance method must be {BASELINE_METHOD}")
    if document["registration_commit"] != contract.registration_commit:
        issues.append("baseline_provenance registration_commit differs from the contract")
    if not _sha256_text(document["l8_manifest_sha256"]):
        issues.append("baseline_provenance l8_manifest_sha256 must be a SHA-256 hex digest")
    runs = document["runs"]
    if (
        not isinstance(runs, list)
        or len(runs) != L8_SESSIONS * L8_RUNS_PER_SESSION
        or not all(
            isinstance(run, dict) and set(run) == {"session", "evidence_sha256", "attempt_rates"}
            for run in runs
        )
    ):
        return [
            *issues,
            "baseline_provenance runs must be ten {session, evidence_sha256, attempt_rates} objects",
        ]
    sessions = [run["session"] for run in runs]
    expected_sessions = [s for s in range(1, L8_SESSIONS + 1) for _ in range(L8_RUNS_PER_SESSION)]
    if any(type(s) is not int for s in sessions) or sorted(sessions) != expected_sessions:
        issues.append("baseline_provenance needs L8 sessions 1-5 with exactly two runs each")
    hashes = [run["evidence_sha256"] for run in runs]
    if not all(_sha256_text(h) for h in hashes) or len(set(hashes)) != len(hashes):
        issues.append("baseline_provenance runs need distinct evidence_sha256 digests")
    rates = [run["attempt_rates"] for run in runs]
    if not all(isinstance(r, list) and len(r) == ATTEMPTS and all(_rate(v) for v in r) for r in rates):
        issues.append("baseline_provenance runs need three finite positive attempt_rates each")
    elif contract.baseline_decode_tps is None:
        issues.append("baseline_provenance needs a contract with B (baseline_decode_tps)")
    elif baseline_rate([v for r in rates for v in r]) != contract.baseline_decode_tps:
        # The accepted core's registered formula; 10 runs x 3 = BASELINE_ATTEMPTS rates.
        issues.append("contract B is not the registered median of the thirty provenance attempt rates")
    if contract.binding_reference != BASELINE_BINDING_PREFIX + document_sha256(document):
        issues.append(
            f"contract binding_reference must be {BASELINE_BINDING_PREFIX}<sha256 of baseline_provenance>"
        )
    return issues


def reason_signals(contract: PerfContract | None, decision: dict, compared: dict) -> dict:
    """ADR-022 lines 306-308: persist the two reason streams separately.

    `present` comes only from the core's decision signals. None means the stream
    was not fully evaluated (unbound field, unreadable or invalid evidence),
    never False. Sample timestamps are the in-scope mismatches from comparisons().
    """
    reasons, signals = set(decision["reasons"]), set(decision["signals"])

    def present(name, bound, unreadable):
        if name in signals:
            return True
        if contract is None or not bound or reasons & {"invalid_evidence", unreadable}:
            return None
        return False

    residency = [
        row["timestamp"]
        for row in compared.get("residency", ())
        if row["in_scope"] is True and row["matches"] is False
    ]
    memory = [
        row["timestamp"]
        for row in compared.get("memory", ())
        if row["in_scope"] is True and row["within_interval"] is False
    ]
    return {
        "residency_changed": {
            "present": present(
                "residency_changed",
                contract is not None and contract.expected_residency is not None,
                "residency_unreadable",
            ),
            "exit_code": 1,
            "basis": "ollama_ps_processor_split_and_model_size",
            "mismatch_timestamps": residency,
        },
        "vram_envelope_exceeded": {
            "present": present(
                "vram_envelope_exceeded",
                contract is not None and contract.loaded_memory_interval is not None,
                "gpu_telemetry_unreadable",
            ),
            "exit_code": 2,
            "basis": "whole_gpu_memory_used_suspicion_interval",
            "meaning": "SUSPECTED competing load, not a proven cause",
            "excursion_timestamps": memory,
        },
    }


def infrastructure_decision(reason: str) -> PerfDecision:
    return PerfDecision(2, "error", (reason,), (), (), (), None, None)


def _time(value: object) -> float | None:
    if type(value) not in (int, float):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def _phase(evidence: RunEvidence, timestamp: float | None) -> str:
    if timestamp is None:
        return "timestamp_unreadable"
    try:
        if timestamp < evidence.load_started_at:
            return "preload"
        if timestamp < evidence.cold_completed_at:
            return "cold"
        if any(r.started_at <= timestamp <= r.ended_at for r in evidence.warmup):
            return "warmup"
        if any(r.started_at <= timestamp <= r.ended_at for a in evidence.attempts for r in a):
            return "steady"
    except _EVALUATION_ERRORS:
        return "phase_unreadable"
    return "between_requests"


def comparisons(contract: PerfContract, evidence: RunEvidence) -> dict:
    """Store every comparison, with a separate scope flag, without inferring residency from VRAM.

    A malformed timestamp is reported per sample (in_scope None); it does not
    discard the readable samples' comparisons.
    """
    expected = asdict(contract.expected_residency) if contract.expected_residency else None
    interval = asdict(contract.loaded_memory_interval) if contract.loaded_memory_interval else None
    residency, memory = [], []
    # The decision core defines the checked interval. Fall back identically on invalid requests.
    try:
        end = _time(_requests(evidence, contract)[-1].ended_at)
    except _EVALUATION_ERRORS:
        end = _time(evidence.monitor_end)
    start = _time(evidence.cold_completed_at)

    def scope(timestamp):
        if timestamp is None or start is None or end is None:
            return None
        return start <= timestamp <= end

    for sample in evidence.residency:
        timestamp = _time(sample.timestamp)
        readable = readable_text(sample.processor_split) and readable_text(sample.model_size)
        residency.append(
            {
                "timestamp": sample.timestamp,
                "phase": _phase(evidence, timestamp),
                "in_scope": scope(timestamp),
                "expected": expected,
                "observed": {"processor_split": sample.processor_split, "model_size": sample.model_size},
                "readable": readable,
                "matches": None
                if not readable or expected is None
                else sample.processor_split == expected["processor_split"]
                and sample.model_size == expected["model_size"],
            }
        )
    for sample in evidence.gpu:
        timestamp = _time(sample.timestamp)
        value = sample.memory_used_mib
        readable = type(value) is int and value >= 0
        memory.append(
            {
                "timestamp": sample.timestamp,
                "phase": _phase(evidence, timestamp),
                "in_scope": scope(timestamp),
                "expected_interval": interval,
                "observed_mib": value,
                "readable": readable,
                "within_interval": None
                if not readable or interval is None
                else interval["min_mib"] <= value <= interval["max_mib"],
                "role": "whole_gpu_suspicion_not_ollama_residency",
            }
        )
    return {"residency": residency, "memory": memory}


def guard_checks(contract: PerfContract, evidence: RunEvidence, decision: PerfDecision) -> dict:
    """Individual guard results for audit; the decision itself stays with evaluate_run."""
    try:
        requests, request_check = _requests(evidence, contract), {"passed": True, "issues": []}
    except _EVALUATION_ERRORS as exc:
        requests = ()
        request_check = {"passed": False, "issues": ["invalid_measurement"], "detail": str(exc)}
    observed_requests = (*evidence.warmup, *requests)
    sources = {
        "core": lambda: _guard_issues(contract, evidence, requests),
        "hardware": lambda: _hardware_issues(contract, evidence.hardware),
        "host": lambda: _host_issues(contract, evidence.host),
        "gpu": lambda: _gpu_issues(contract, evidence, observed_requests),
        "idle": lambda: _idle_issues(contract, evidence, observed_requests),
        "warmup": lambda: (
            assess_warmup(evidence.warmup, evidence.gpu, evidence.cold_completed_at, contract.guards).issues
        ),
    }
    evaluated, codes = set(), set()
    for name, source in sources.items():
        try:
            codes.update(source())
            evaluated.add(name)
        except _EVALUATION_ERRORS:
            pass
    checks = {}
    mapping = GUARD_CHECKS | (LINUX_GUARD_CHECKS if contract.platform == PLATFORM_LINUX else {})
    for name, (source, names) in mapping.items():
        found = [code for code in names if code in codes]
        checks[name] = {
            "passed": None if source not in evaluated else not found,
            "issues": found if source in evaluated else [f"{source}_unreadable"],
        }
    known = {code for _, names in mapping.values() for code in names}
    unmapped = sorted(codes - known)
    if unmapped:  # A new core code is never dropped from the audit view.
        checks["other"] = {"passed": False, "issues": unmapped}
    checks["requests"] = request_check
    reasons = set(decision.reasons)
    # evaluate_run collapses some malformed inputs to invalid_evidence before or
    # during its residency pass; then readability is unknown, not passed.
    checks["residency_readable"] = {
        "passed": None if "invalid_evidence" in reasons else "residency_unreadable" not in reasons,
        "issues": [code for code in ("residency_unreadable", "invalid_evidence") if code in reasons],
    }
    return checks


def analyze_document(snapshot: dict, document: dict) -> tuple[dict, dict, dict, dict]:
    """One decision authority: the accepted pure core, including whole-run precedence.

    Returns (decision, comparisons, guard results, reason signals).
    """
    try:
        contract = PerfContract.from_snapshot(snapshot)
        evidence = evidence_from_document(document)
    except (ValueError, TypeError, AttributeError, OverflowError):
        decision = asdict(infrastructure_decision("invalid_evidence"))
        return (
            decision,
            {},
            {"issues": ["invalid_evidence"], "valid": False, "checks": {}},
            reason_signals(None, decision, {}),
        )
    decision = evaluate_run(contract, evidence)
    try:
        requests = _requests(evidence, contract)
    except _EVALUATION_ERRORS:
        requests = ()
    try:
        issues = list(dict.fromkeys(_guard_issues(contract, evidence, requests)))
    except _EVALUATION_ERRORS:
        issues = ["invalid_evidence"]
    checks = guard_checks(contract, evidence, decision)
    # Malformed values must not make evidence import fail after the core classified it as exit 2.
    try:
        observed = comparisons(contract, evidence)
    except _EVALUATION_ERRORS:
        observed = {"residency": [], "memory": [], "unreadable": True}
    result = asdict(decision)
    guards = {
        "issues": issues,
        "checks": checks,
        "valid": all(check["passed"] is True for check in checks.values()),
        "algorithm_version": contract.algorithm_version,
    }
    if contract.platform == PLATFORM_LINUX:
        # Amendment 5 4.12 rule 3: every run reports the 0x20 samples that do not invalidate it.
        try:
            guards["sw_thermal_outside_decode"] = sw_thermal_outside_decode(
                contract, evidence, (*evidence.warmup, *requests)
            )
        except _EVALUATION_ERRORS:
            guards["sw_thermal_outside_decode"] = None
    return (
        result,
        observed,
        guards,
        reason_signals(contract, result, observed),
    )
