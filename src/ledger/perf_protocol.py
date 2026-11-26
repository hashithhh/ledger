"""Run 8B Gate 4: one independent run in pre-registration §4 order. Owner-run only; no I/O on import.

Order: pins and prompt manifest -> telemetry live -> preflight (checklist, RAM, AC,
scheme, start temperature) -> unload and verify absence -> pre-load VRAM -> 10 s
idle -> cold load -> warm-up until the core's stability rule -> 3 x 12 scored
requests -> record-only idle diagnostics. Transport is Gate 2's OllamaCollector
(httpx socket timeout = contract request_timeout_s on connect/read/write/pool,
plus its total-deadline check). The decision comes only from the accepted core
via perf_evidence.analyze_document; Gate 4 can only add exit-2 reasons (pins,
preflight, failed requests, latched telemetry failures), never a pass.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import threading
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx

from ledger.perf_collector import CollectedRequest, JsonlJournal, OllamaCollector, strict_json
from ledger.perf_contract import PLATFORM_LINUX, GuardParameters, PerfContract
from ledger.perf_evidence import analyze_document, document_sha256, model_export_sha256_of
from ledger.perf_gate import (
    ATTEMPTS,
    REQUESTS_PER_ATTEMPT,
    DecodeRecord,
    Hardware,
    InvalidMeasurement,
    RunEvidence,
    assess_warmup,
)
from ledger.perf_labels import REHEARSAL_WORKLOAD
from ledger.perf_linux_setup import compute_apps_issue, preflight_linux_platform
from ledger.perf_loop import Telemetry, activity_summary
from ledger.perf_preflight import (
    HARDWARE_QUERY,
    TEMPERATURE_QUERY,
    Checklist,
    PreflightFailure,
    client_config_sha256,
    parse_hardware,
    preflight_conditions,
    preflight_preload,
)
from ledger.perf_telemetry import capture_conditions

# Pre-registration §3 workload and §4 warm-up/diagnostic prompt, verbatim.
SUBJECTS = (
    "GPUs versus CPUs",
    "Hash table collisions",
    "Reliable TCP delivery",
    "Database transactions",
    "Virtual memory paging",
    "Binary search invariants",
    "Cache locality",
    "Public key encryption",
    "Sorting algorithm tradeoffs",
    "Garbage collection",
    "Filesystem journaling",
    "Network congestion control",
)
PROMPT_TEMPLATE = (
    "{a}:{j:02d} {subject}: Write about 300 words explaining the topic for a technically curious adult. "
    "Use concrete examples and complete sentences. Continue until the explanation is complete."
)
WARMUP_PROMPT = (
    "Wake calibration: Explain how a computer executes a program, in about 300 words. "
    "Use concrete examples and complete sentences. Continue until the explanation is complete."
)
POST_IDLE_S = 60.0  # §4 step 4, record-only diagnostics.
# Runner bounds, not registered guards: how long to wait for telemetry, cooling and unload.
STARTUP_S = 15.0
COOL_WAIT_S = 600.0
UNLOAD_WAIT_S = 30.0
# Pre-run cool wait (Amendment 6, PROPOSED), before each L8 run and outside it: unload, then hold
# at most INTERCOOL_TARGET_C for INTERCOOL_HOLD_S, polled every INTERCOOL_POLL_S. Runner bounds with
# 2 C of margin under the registered 40 C start guard, which is unchanged.
INTERCOOL_TARGET_C = 38
INTERCOOL_HOLD_S = 60.0
INTERCOOL_POLL_S = 5.0
INTERCOOL_MAX_S = 2700.0


def prompt_manifest() -> list[dict]:
    return [
        {"id": f"a{a}-p{j:02d}", "prompt": PROMPT_TEMPLATE.format(a=a, j=j, subject=subject)}
        for a in range(1, ATTEMPTS + 1)
        for j, subject in enumerate(SUBJECTS, 1)
    ]


def manifest_sha256(manifest: list[dict]) -> str:
    return hashlib.sha256(json.dumps(manifest, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


class Abort(Exception):
    def __init__(self, *reasons: str, preflight: list[PreflightFailure] | None = None):
        super().__init__(", ".join(reasons))
        self.reasons, self.preflight = list(reasons), preflight or []


@dataclass
class RunEnvironment:
    contract: PerfContract
    collector: OllamaCollector
    telemetry: Telemetry
    checklist: Checklist
    runner: Callable
    clock: Callable[[], float]
    sleep: Callable[[float], None]
    utc: Callable[[], str]
    journal: JsonlJournal | None = None
    fake: bool = False
    spawn: bool = True
    rehearsal: bool = False
    # Linux (Amendment 5): where /proc, /sys and /usr/local are read. The dry run points it at a
    # fake tree; real runs read the machine.
    linux_root: Path = Path("/")
    # Amendment 5 4.9 / O6, rehearsal only: called with the scored-request index before each scored
    # request, so the owner can start a foreign GPU workload while a measured request is in flight.
    before_scored: Callable[[int], None] | None = None


@dataclass
class RunCapture:
    """Everything one run collected; evaluation is separate and uses only the core."""

    contract_snapshot: dict
    fake: bool
    infra: list[str] = field(default_factory=list)
    preflight: list[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    requests: list[dict] = field(default_factory=list)
    evidence: RunEvidence | None = None
    telemetry: dict = field(default_factory=dict)

    @property
    def evidence_document(self) -> dict | None:
        return None if self.evidence is None else asdict(self.evidence)


def preload_settled(samples: Sequence, absent_at: float, rules: GuardParameters) -> bool:
    """Whether the pre-load window may start (Amendment 5 4.10 settle rule, O2).

    Every GPU sample in a continuous span of `rules.preload_settle_s` after verified absence must
    be at or under the pre-load bound (and at or over its minimum). The span is the trailing run of
    in-bound samples taken after `absent_at`; an out-of-bound or unreadable sample, or a gap longer
    than `max_gpu_gap_s` between two samples, restarts it. With `preload_settle_s` 0 (the Windows
    registration) this is the old rule: the latest fresh sample is inside the envelope.
    """
    span_start = None
    previous = None
    for sample in samples:
        if sample.timestamp <= absent_at:
            continue
        memory = sample.memory_used_mib
        inside = (
            type(memory) is int and rules.preload_memory_min_mib <= memory <= rules.preload_memory_max_mib
        )
        gap = previous is not None and sample.timestamp - previous > rules.max_gpu_gap_s
        if not inside:
            span_start = None
        elif span_start is None or gap:
            span_start = sample.timestamp
        previous = sample.timestamp
    if span_start is None or previous is None:
        return False
    return previous - span_start >= rules.preload_settle_s


def _latest(samples: list):
    return samples[-1] if samples else None


def _wait_ready(env: RunEnvironment) -> None:
    began = env.clock()
    while not env.telemetry.ready():
        failures = env.telemetry.check()
        if failures:
            raise Abort(*failures)
        if env.clock() - began > STARTUP_S:
            raise Abort("telemetry_not_ready")
        env.sleep(env.contract.guards.gpu_period_s)


def _wait_record(began: float, ended: float, max_s: float, timed_out: bool) -> dict:
    """A bounded runner wait; it always ends before monitor_start, outside the monitored and scored span."""
    return {
        "started_at": began,
        "ended_at": ended,
        "seconds": ended - began,
        "max_s": max_s,
        "timed_out": timed_out,
    }


def _cool(env: RunEnvironment) -> dict:
    """§4 step 1, "Cool to the start bound": wait at most COOL_WAIT_S; a timeout is exit 2."""
    rules, began = env.contract.guards, env.clock()
    while env.clock() - began < COOL_WAIT_S:
        sample = _latest(env.telemetry.gpu.snapshot())
        temperature = None if sample is None else sample.temperature_c
        if type(temperature) in (int, float) and temperature <= rules.max_start_temperature_c:
            return _wait_record(began, env.clock(), COOL_WAIT_S, False)
        _check(env)
        env.sleep(rules.host_period_s)
    return _wait_record(began, env.clock(), COOL_WAIT_S, True)


def _read_temperature(runner: Callable) -> int | None:
    try:
        result = runner(TEMPERATURE_QUERY, timeout=INTERCOOL_POLL_S)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = (result.stdout or "").splitlines() if result.returncode == 0 else []
    text = lines[0].strip() if lines else ""
    return int(text) if text.isdigit() else None


def wait_gpu_cool(
    *,
    runner: Callable,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    unload: Callable[[], dict],
) -> dict:
    """Unload, then wait until every reading for INTERCOOL_HOLD_S is <= INTERCOOL_TARGET_C.

    An unreadable or warmer reading restarts the hold; after INTERCOOL_MAX_S the record says timed_out
    and the caller must not start the run. `series` is [seconds since start, reading or None].
    """
    unloaded = unload()
    began = clock()
    since: float | None = None
    series: list[list] = []
    while True:
        now = clock()
        temperature = _read_temperature(runner)
        series.append([round(now - began, 3), temperature])
        if temperature is not None and temperature <= INTERCOOL_TARGET_C:
            since = now if since is None else since
            done = now - since >= INTERCOOL_HOLD_S
        else:
            since, done = None, False
        timed_out = not done and now - began >= INTERCOOL_MAX_S
        if done or timed_out:
            return {
                "target_c": INTERCOOL_TARGET_C,
                "hold_s": INTERCOOL_HOLD_S,
                "poll_s": INTERCOOL_POLL_S,
                "max_s": INTERCOOL_MAX_S,
                "unload": unloaded,
                "started_at": began,
                "ended_at": now,
                "waited_s": now - began,
                "timed_out": timed_out,
                "series": series,
            }
        sleep(INTERCOOL_POLL_S)


def _check(env: RunEnvironment) -> None:
    failures = env.telemetry.check()
    if failures:
        raise Abort(*failures)


def _post(env: RunEnvironment, kind: str, path: str, body: dict, timeout: float) -> dict:
    """Metadata/unload POSTs through the collector's client (same transport and pins)."""
    started, raw, status, error = env.clock(), b"", None, None
    try:
        response = env.collector.http.post(path, json=body, timeout=timeout)
        raw, status = response.content, response.status_code
        if status != 200:
            raise InvalidMeasurement(f"{kind}_http_error")
        return strict_json(raw)
    except httpx.HTTPError as exc:
        error = type(exc).__name__
        raise InvalidMeasurement(f"{kind}_transport_error") from exc
    except InvalidMeasurement as exc:
        error = str(exc)
        raise
    finally:
        if env.journal:
            env.journal.write(
                {
                    "kind": kind,
                    "path": path,
                    "request": body,
                    "started_at": started,
                    "ended_at": env.clock(),
                    "http_status": status,
                    "error": error,
                    "raw_response": raw.decode("utf-8", errors="replace"),
                }
            )


def model_export_sha256(env: RunEnvironment) -> str:
    """sha256 of the canonical /api/show JSON for the pinned model (no inference)."""
    show = _post(env, "show", "/api/show", {"model": env.contract.model}, env.contract.guards.max_host_gap_s)
    return model_export_sha256_of(show)


def client_version(text: str) -> str | None:
    """`ollama --version` text; UNVERIFIED format: a client warning line wins over the server line."""
    client = re.search(r"client version is (\S+)", text)
    server = re.search(r"ollama version is (\S+)", text)
    match = client or server
    return match.group(1) if match else None


def _unload_and_verify(env: RunEnvironment, waits: dict) -> bool:
    """Unload, verify absence, then wait for VRAM to drop; both share one UNLOAD_WAIT_S budget."""
    try:
        _post(
            env,
            "unload",
            "/api/generate",
            {"model": env.contract.model, "keep_alive": 0},
            env.contract.guards.request_timeout_s,
        )
    except InvalidMeasurement as exc:
        raise Abort(str(exc)) from exc
    rules, began = env.contract.guards, env.clock()
    absent = False
    while True:
        capture = env.collector.capture_residency(require_loaded=False)
        if capture.error is None and capture.residency is None and capture.api_model is None:
            absent = True
            break
        if env.clock() - began > UNLOAD_WAIT_S:
            break
        env.sleep(rules.host_period_s)
    waits["unload_absence"] = _wait_record(began, env.clock(), UNLOAD_WAIT_S, not absent)
    if not absent:
        return False
    # VRAM release can lag the API: wait until the GPU samples taken after absence was verified
    # settle inside the pre-load envelope (preload_settled). Preflight judges the latest one; the 10 s
    # idle check covers all later samples. Samples before that point are recorded, not judged.
    absent_at, settled = env.clock(), False
    while env.clock() - began <= UNLOAD_WAIT_S:
        if preload_settled(env.telemetry.gpu.snapshot(), absent_at, rules):
            settled = True
            break
        _check(env)
        env.sleep(rules.gpu_period_s)
    waits["vram_settle"] = _wait_record(absent_at, env.clock(), UNLOAD_WAIT_S, not settled)
    return True


def _request(
    env: RunEnvironment, capture: RunCapture, prompt_id: str, prompt: str, phase: str
) -> CollectedRequest:
    result = env.collector.generate(prompt_id, prompt, phase=phase)
    terminal = result.terminal or {}
    capture.requests.append(
        {
            "prompt_id": prompt_id,
            "phase": phase,
            "started_at": result.started_at,
            "ended_at": result.ended_at,
            "eval_count": terminal.get("eval_count"),
            "eval_duration": terminal.get("eval_duration"),
            "error": result.error,
        }
    )
    return result


def run_once(
    env: RunEnvironment,
    *,
    attempts: int = ATTEMPTS,
    diagnostic: Callable | None = None,
    scored_requests_per_attempt: int = REQUESTS_PER_ATTEMPT,
) -> RunCapture:
    """One independent run. `attempts` is 3 for a gate run, 1 for an L9 calibration attempt."""
    if (
        type(scored_requests_per_attempt) is not int
        or not 1 <= scored_requests_per_attempt <= REQUESTS_PER_ATTEMPT
    ):
        raise ValueError("scored request count must be between one and twelve")
    if env.rehearsal != (env.contract.workload_id == REHEARSAL_WORKLOAD):
        raise ValueError("rehearsal execution requires the non-importable rehearsal workload identity")
    if not env.rehearsal and scored_requests_per_attempt != REQUESTS_PER_ATTEMPT:
        raise ValueError("only a labelled rehearsal can shorten scored requests")
    contract, rules = env.contract, env.contract.guards
    capture = RunCapture(contract.to_snapshot(), env.fake)
    capture.meta = {"started_utc": env.utc(), "attempts_planned": attempts}
    manifest = prompt_manifest()
    marks: dict[str, float] = {}
    warmup: list[DecodeRecord] = []
    scored: list[list[DecodeRecord]] = []
    hardware, absent = None, False
    done = threading.Event()
    watchdog = None
    try:
        if manifest_sha256(manifest) != contract.prompt_manifest_sha256:
            raise Abort("prompt_manifest_mismatch")
        if client_config_sha256(contract) != contract.client_config_sha256:
            raise Abort("client_config_changed")
        env.telemetry.start(spawn=env.spawn)
        if env.spawn:  # Also latch short stalls between explicit checks (never a silent gap).

            def watch():
                while not done.is_set():
                    env.telemetry.check()
                    done.wait(rules.gpu_period_s)

            watchdog = threading.Thread(target=watch, name="perf-watchdog", daemon=True)
            watchdog.start()
        _wait_ready(env)
        try:
            capture.meta["identity"] = env.collector.capture_identity()
            export = model_export_sha256(env)
        except InvalidMeasurement as exc:
            raise Abort(str(exc)) from exc
        capture.meta["observed_model_export_sha256"] = export
        if export != contract.model_export_sha256 and not (
            env.rehearsal and contract.model_export_sha256 is None
        ):
            raise Abort("model_export_changed")
        version = env.runner(("ollama", "--version"), timeout=rules.max_host_gap_s)
        capture.meta["client_version_raw"] = version.stdout
        observed_client = client_version(version.stdout or "")
        if observed_client is None:
            raise Abort("client_version_unreadable")
        if observed_client != contract.ollama_client_version:
            raise Abort("client_version_changed")
        query = env.runner(HARDWARE_QUERY, timeout=rules.max_host_gap_s)
        capture.meta["hardware_raw"] = query.stdout
        hardware = parse_hardware(query.stdout or "", env.checklist.performance_mode)
        linux = contract.platform == PLATFORM_LINUX
        if linux:
            # Amendment 5 4.1, 4.2, 4.4, 4.5 rule 3, items 16 and 19; the record replaces the
            # PowerShell conditions capture (record-only extras live in the host channel).
            linux_failures, linux_record = preflight_linux_platform(
                contract, runner=env.runner, root=env.linux_root, rehearsal=env.rehearsal
            )
            capture.meta["conditions"] = {"raw": None, "parsed": linux_record, "error": None}
        else:
            linux_failures = []
            conditions = capture_conditions(runner=env.runner, clock=env.clock, journal=env.journal)
            capture.meta["conditions"] = {
                "raw": conditions.raw,
                "parsed": conditions.conditions,
                "error": conditions.error,
            }
        capture.meta["checklist"] = asdict(env.checklist)
        waits = capture.meta["waits"] = {"cooldown": _cool(env)}
        failures = preflight_conditions(
            contract,
            _latest(env.telemetry.host.snapshot()),
            _latest(env.telemetry.gpu.snapshot()),
            env.checklist,
        ) + [PreflightFailure(f.code, f.message) for f in linux_failures]
        timeouts = ["cooldown_timeout"] if waits["cooldown"]["timed_out"] else []
        if failures or timeouts:
            raise Abort("preflight_failed", *timeouts, preflight=failures)
        absent = _unload_and_verify(env, waits)
        failures = preflight_preload(contract, _latest(env.telemetry.gpu.snapshot()), absent)
        timeouts = [
            f"{name}_timeout"
            for name in ("unload_absence", "vram_settle")
            if waits.get(name, {}).get("timed_out")
        ]
        if failures or timeouts:
            raise Abort("preflight_failed", *timeouts, preflight=failures)
        if linux and (issue := compute_apps_issue(env.runner, loaded=False)):
            # 4.9: with the model absent, --query-compute-apps must list nothing.
            raise Abort(
                "preflight_failed", preflight=[PreflightFailure(issue, "a compute process holds the GPU")]
            )
        _check(env)
        marks["monitor_start"] = env.clock()
        env.sleep(rules.idle_check_s)
        _check(env)
        marks["load_started_at"] = env.clock()
        cold = _request(env, capture, "cold", WARMUP_PROMPT, "cold")
        if cold.error:
            raise Abort(f"cold_request_failed:{cold.error}")
        marks["cold_completed_at"] = cold.ended_at
        if linux and (issue := compute_apps_issue(env.runner, loaded=True)):
            raise Abort(issue)  # 4.9: after load, only Ollama's llama-server.
        stable = False
        while len(warmup) < rules.warmup_max_requests:
            result = _request(env, capture, f"warmup-{len(warmup) + 1:02d}", WARMUP_PROMPT, "warmup")
            if result.error:
                raise Abort(f"warmup_request_failed:{result.error}")
            warmup.append(result.as_decode_record())
            assessed = assess_warmup(warmup, env.telemetry.gpu.snapshot(), cold.ended_at, rules)
            capture.meta["warmup"] = {
                "count": len(warmup),
                "stable": assessed.stable,
                "issues": assessed.issues,
            }
            if assessed.stable or set(assessed.issues) - {"unstable_warmup"}:
                stable = assessed.stable
                break
            _check(env)
        if stable and diagnostic is not None:
            diagnostic(env, capture)
        elif stable:
            for a in range(1, attempts + 1):
                records = []
                start = (a - 1) * REQUESTS_PER_ATTEMPT
                for item in manifest[start : start + scored_requests_per_attempt]:
                    if env.before_scored is not None:
                        if not env.rehearsal:
                            raise Abort("before_scored_outside_rehearsal")
                        env.before_scored(sum(map(len, scored)) + len(records))
                    result = _request(env, capture, item["id"], item["prompt"], "steady")
                    if result.error:
                        raise Abort(f"scored_request_failed:{item['id']}:{result.error}")
                    records.append(result.as_decode_record())
                scored.append(records)
                _check(env)
        marks["monitor_end"] = env.clock()
        _check(env)
        if linux and (issue := compute_apps_issue(env.runner, loaded=True)):
            capture.infra.append(issue)  # 4.9: at the end, only llama-server; diagnostics still run.
        if diagnostic is None:
            env.sleep(POST_IDLE_S)
            for phase in ("first_after_idle_60s", "wake", "after_wake"):  # Record-only, never gated.
                _request(env, capture, phase, WARMUP_PROMPT, phase)
    except Abort as exc:
        capture.infra.extend(exc.reasons)
        capture.preflight.extend(asdict(f) for f in exc.preflight)
    except (OSError, ValueError) as exc:  # subprocess/collector failures not already classified.
        capture.infra.append(f"runner_error:{type(exc).__name__}")
    finally:
        latched = env.telemetry.check()
        capture.infra.extend(r for r in latched if r not in capture.infra)
        done.set()
        env.telemetry.stop()
        if watchdog is not None:
            watchdog.join(timeout=5)
        capture.telemetry = env.telemetry.record()
        phases = {}
        for name, phase in (("warmup", "warmup"), ("scored", "steady")):
            requests = [r for r in capture.requests if r["phase"] == phase]
            phases[name] = (requests[0]["started_at"], requests[-1]["ended_at"]) if requests else None
        capture.meta["owner_activity"] = activity_summary(env.telemetry.host, phases)
        capture.meta["ended_utc"] = env.utc()
    if "monitor_start" in marks:
        end = marks.get("monitor_end", env.clock())
        load = marks.get("load_started_at", end)

        def window(samples):
            return tuple(s for s in samples if marks["monitor_start"] <= s.timestamp <= end)

        gpu = window(env.telemetry.gpu.snapshot())
        preload = [s for s in gpu if s.timestamp < load]
        capture.evidence = RunEvidence(
            contract.sha256,
            hardware if isinstance(hardware, Hardware) else Hardware(None, None, None, None, None, None),
            marks["monitor_start"],
            end,
            load,
            marks.get("cold_completed_at", end),
            absent,
            preload[-1].memory_used_mib if preload else None,
            env.checklist.confirmed,
            tuple(warmup),
            tuple(tuple(r) for r in scored),
            gpu,
            window(env.telemetry.host.snapshot()),
            window(env.telemetry.residency.snapshot()),
            window(env.telemetry.processes.snapshot()) if env.telemetry.processes is not None else (),
        )
        capture.meta["marks"] = marks
    return capture


def gate_result(capture: RunCapture) -> dict:
    """The accepted core's decision; Gate 4 infrastructure reasons can only force exit 2."""
    if capture.evidence is None:
        core = {
            "exit_code": 2,
            "state": "error",
            "reasons": ["invalid_evidence"],
            "signals": [],
            "attempt_rates": [],
            "attempt_passes": [],
            "run_median_rate": None,
            "decode_regressed": None,
        }
        analysis, evidence_sha = {"comparisons": {}, "guard_results": {}, "reason_signals": {}}, None
    else:
        document = capture.evidence_document
        decision, comparisons, guards, signals = analyze_document(capture.contract_snapshot, document)
        core = {**decision, "reasons": list(decision["reasons"]), "signals": list(decision["signals"])}
        core["attempt_rates"], core["attempt_passes"] = (
            list(core["attempt_rates"]),
            list(core["attempt_passes"]),
        )
        analysis = {"comparisons": comparisons, "guard_results": guards, "reason_signals": signals}
        evidence_sha = document_sha256(document)
    final = dict(core)
    if capture.infra:
        final.update(
            exit_code=2, state="error", reasons=list(dict.fromkeys([*capture.infra, *core["reasons"]]))
        )
    return {"decision": final, "core_decision": core, "analysis": analysis, "evidence_sha256": evidence_sha}
