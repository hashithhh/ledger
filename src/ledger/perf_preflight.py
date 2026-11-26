"""Run 8B Gate 4 shared preflight and owner checklist; pure checks, no I/O on import.

Every bound comes from the contract's GuardParameters (pre-registration §4),
never from this module: free RAM >= min_ram_gib, AC online, registered power
scheme GUID, start temperature <= max_start_temperature_c, and pre-load
`memory.used` within [preload_memory_min_mib, preload_memory_max_mib] with the
model verified absent. Any failure is exit 2 with a message naming the guard.
The owner, not the coding agent, closes apps and confirms the checklist.
"""

from __future__ import annotations

import base64
import json
import math
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from ledger.perf_collector import OllamaCollector, strict_json
from ledger.perf_contract import PLATFORM_LINUX, PerfContract
from ledger.perf_evidence import document_sha256
from ledger.perf_gate import REQUESTS_PER_ATTEMPT, GpuSample, Hardware, HostSample, InvalidMeasurement
from ledger.perf_linux_setup import closed_process_config_linux, closed_processes_running, process_snapshot

# Pre-registration §4 owner pre-run checklist, in its own words where possible.
APP_CHECKLIST = (
    "Save work and close optional ChatGPT/Claude/Codex, WhatsApp, browser/Edge WebView hosts, "
    "Rainmeter and other GPU-using desktop apps.",
    "Record the fan/performance mode BEFORE closing optional Acer UI apps; do not stop required "
    "control services.",
    "No competing compute/3D/video work, no concurrent tests, builds or judge runs.",
    "The laptop is on AC power with the registered power scheme active.",
)

# The temperature reader of scratchpad/l8-session.sh, used by the pre-run cool wait (Amendment 6,
# PROPOSED); the first line is the GPU the contract names (one GPU on the registered laptop).
TEMPERATURE_QUERY = ("nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits")
HARDWARE_QUERY = (
    "nvidia-smi",
    "--query-gpu=name,driver_version,memory.total,power.default_limit,power.max_limit",
    "--format=csv,noheader",
)

# Unregistered build parameters, checked before telemetry/requests, never in a gate decision.
CLOSED_PROCESSES = Path(__file__).with_name("perf_closed_processes.json")
HOST_JOURNAL_BYTES = 62 * 1024
GPU_JOURNAL_BYTES = 512
DISK_RESERVE_FACTOR = 2
PROCESS_SNAPSHOT_TIMEOUT_S = 3.0
PROCESS_NAMES_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$names = @(Get-Process | Select-Object -ExpandProperty ProcessName)
[Console]::Out.WriteLine((ConvertTo-Json -InputObject $names -Compress))
"""


def journal_estimate(contract: PerfContract, plan: list[dict]) -> dict:
    """Conservative capacity planning, not a registered duration or output-size maximum.

    Plan the entire invocation, including L8 prefill. Warm-up can overshoot its time limit by
    one request before the core assesses it; using all 30 request deadlines is another ceiling.
    Additional six metadata deadlines and one GPU header per telemetry run are build estimates.
    """
    from ledger.perf_protocol import COOL_WAIT_S, POST_IDLE_S, STARTUP_S, UNLOAD_WAIT_S

    rules = contract.guards
    warmup = min(
        rules.warmup_max_requests * rules.request_timeout_s,
        rules.warmup_max_s + rules.request_timeout_s,
    )
    preparation = (
        STARTUP_S
        + COOL_WAIT_S
        + UNLOAD_WAIT_S
        + 6 * rules.max_host_gap_s
        + rules.request_timeout_s
        + rules.idle_check_s
        + rules.request_timeout_s
        + warmup
    )
    seconds = 0.0
    for run in plan:
        if run["prefill"]:
            seconds += preparation + (10 + 5) * rules.request_timeout_s
        else:
            seconds += (
                preparation
                + run["attempts"]
                * run.get("scored_requests_per_attempt", REQUESTS_PER_ATTEMPT)
                * rules.request_timeout_s
                + POST_IDLE_S
                + 3 * rules.request_timeout_s
            )
    # +1 accounts for a sample immediately at start of each telemetry run.
    host_samples = math.ceil(seconds / rules.host_period_s) + len(plan)
    gpu_samples = math.ceil(seconds / rules.gpu_period_s) + len(plan)
    return {
        "planned_seconds": seconds,
        "planned_runs": len(plan),
        "host_samples": host_samples,
        "gpu_samples": gpu_samples,
        "host_bytes_per_sample": HOST_JOURNAL_BYTES,
        "gpu_bytes_per_sample": GPU_JOURNAL_BYTES,
        "gpu_headers": len(plan),
        "estimated_bytes": host_samples * HOST_JOURNAL_BYTES + (gpu_samples + len(plan)) * GPU_JOURNAL_BYTES,
        "reserve_factor": DISK_RESERVE_FACTOR,
    }


def closed_process_config(*, require_reviewed=False, closed_file: Path | None = None) -> dict:
    """Read the actual hashed list; only dry runs/rehearsals may use PROPOSED."""
    try:
        document = json.loads((closed_file or CLOSED_PROCESSES).read_text(encoding="utf-8"))
        if (
            document["format"] != "ledger-perf-closed-processes/v1"
            or document["status"] not in {"PROPOSED", "OWNER_REVIEWED"}
            or not isinstance(document["processes"], list)
            or not document["processes"]
        ):
            raise ValueError("closed process file shape")
        names = [entry["executable"] for entry in document["processes"]]
        if any(
            not isinstance(n, str) or not re.fullmatch(r"[A-Za-z0-9_. -]+\.exe", n, re.IGNORECASE)
            for n in names
        ):
            raise ValueError("closed executable names unreadable")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError("closed_processes_unreadable: review the hashed deny file") from exc
    if any(n.casefold().startswith("ollama") for n in names):
        raise ValueError("closed_processes_invalid: Ollama and its tray app must never be denied")
    if document["status"] == "PROPOSED":
        if require_reviewed:
            raise ValueError(
                "closed_processes_unreviewed: review the deny list and set status to OWNER_REVIEWED "
                "before a real session; rebuild manifests after that edit"
            )
        print("WARNING: deny-list status PROPOSED; accepted only for dry runs/rehearsals", flush=True)
    return document


def session_ollama_check(contract: PerfContract, *, transport=None) -> dict:
    """Metadata-only session refusal, before checklist/output creation; no journal or inference."""
    try:
        with OllamaCollector(contract, transport=transport) as collector:
            body = strict_json(collector.capture_json("/api/version"))
        if body.get("version") != contract.ollama_version:
            raise ValueError("version missing or differs from contract")
    except (httpx.HTTPError, OSError, ValueError, InvalidMeasurement) as exc:
        raise ValueError(
            "ollama_session_unavailable: /api/version unreachable, unreadable or version differs; "
            "start Ollama and verify its version before retrying the session"
        ) from exc
    return {"endpoint": "/api/version", "version": body["version"]}


def session_preflight(
    contract: PerfContract,
    out_root: Path,
    plan: list[dict],
    *,
    runner,
    disk_usage=None,
    closed_file: Path | None = None,
    require_reviewed=False,
    linux_processes=None,
) -> dict:
    """Build-only refusals before telemetry or requests. No process is closed or killed here.

    Linux (Amendment 5 4.8): the hashed Linux deny list against a /proc snapshot (exe basename, or
    comm where exe is unreadable; case-sensitive), never refusing ollama*, llama-server, or the
    runner and its ancestors. `linux_processes` injects the snapshot for the dry run and tests.
    """
    if contract.platform == PLATFORM_LINUX:
        document = closed_process_config_linux(require_reviewed=require_reviewed, closed_file=closed_file)
        try:
            processes = (linux_processes or process_snapshot)()
        except OSError as exc:
            raise ValueError("process_snapshot_unreadable: cannot read /proc") from exc
        closed = closed_processes_running(document, processes, os.getpid())
        if closed:
            raise ValueError("closed_processes_running: " + ", ".join(closed))
    else:
        document = closed_process_config(require_reviewed=require_reviewed, closed_file=closed_file)
        names = [entry["executable"] for entry in document["processes"]]
        encoded = base64.b64encode(PROCESS_NAMES_SCRIPT.encode("utf-16-le")).decode("ascii")
        try:
            result = runner(
                ("powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded),
                timeout=PROCESS_SNAPSHOT_TIMEOUT_S,
            )
            running = json.loads(result.stdout)
            if (
                result.returncode
                or not isinstance(running, list)
                or any(not isinstance(n, str) for n in running)
            ):
                raise ValueError("process names unreadable")
        except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
            raise ValueError("process_snapshot_unreadable: cannot check closed apps") from exc
        running = {n.casefold().removesuffix(".exe") for n in running}
        closed = sorted(n for n in names if n.casefold().removesuffix(".exe") in running)
        if closed:
            raise ValueError("closed_processes_running: " + ", ".join(closed))

    estimate = journal_estimate(contract, plan)
    volume_path = Path(out_root).resolve()
    while not volume_path.exists() and volume_path != volume_path.parent:
        volume_path = volume_path.parent
    try:
        free = (disk_usage or shutil.disk_usage)(volume_path).free
        if type(free) is not int or free < 0:
            raise ValueError("free bytes unreadable")
    except (OSError, ValueError) as exc:
        raise ValueError("disk_space_unreadable: cannot check the output volume") from exc
    required = DISK_RESERVE_FACTOR * estimate["estimated_bytes"]
    if free < required:
        raise ValueError(
            f"disk_space_insufficient: output drive has {free} bytes; requires {required} "
            f"(2x journal estimate {estimate['estimated_bytes']})"
        )
    return {
        "label": "UNREGISTERED BUILD PREFLIGHT - BEFORE TELEMETRY",
        "closed_file_status": document["status"],
        "closed_processes_running": closed,
        "disk_free_bytes": free,
        "disk_required_bytes": required,
        "journal_estimate": estimate,
    }


@dataclass(frozen=True, slots=True)
class PreflightFailure:
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class Checklist:
    confirmed: bool
    performance_mode: str | None
    rebooted: bool | None
    answers: tuple[tuple[str, str], ...]
    fake: bool = False


def confirm_checklist(ask: Callable[[str], str], *, ask_reboot: bool) -> Checklist:
    """Each item needs a typed 'yes'; anything else leaves the run unconfirmed (exit 2)."""
    answers, confirmed = [], True
    for item in APP_CHECKLIST:
        answer = ask(f"{item}\n  Type 'yes' to confirm: ").strip()
        answers.append((item, answer))
        confirmed = confirmed and answer == "yes"
    mode = ask("Current fan/performance mode, exactly as recorded: ").strip() or None
    answers.append(("performance_mode", mode or ""))
    rebooted = None
    if ask_reboot:
        answer = ask("Did this session start right after a reboot? Type 'yes' or 'no': ").strip()
        answers.append(("rebooted", answer))
        rebooted = {"yes": True, "no": False}.get(answer)
        confirmed = confirmed and rebooted is not None
    return Checklist(confirmed and mode is not None, mode, rebooted, tuple(answers))


def fake_checklist(contract: PerfContract, *, rebooted: bool | None) -> Checklist:
    """Dry-run only: labelled FAKE, never an owner confirmation."""
    return Checklist(True, contract.performance_mode, rebooted, (("FAKE-DRY-RUN", "auto"),), fake=True)


def _number(value: object) -> float | None:
    if type(value) not in (int, float) or not math.isfinite(value):
        return None
    return float(value)


def preflight_conditions(
    contract: PerfContract, host: HostSample | None, gpu: GpuSample | None, checklist: Checklist
) -> list[PreflightFailure]:
    """Before unloading: checklist, RAM, AC, power scheme and start temperature."""
    rules, failures = contract.guards, []
    if not checklist.confirmed:
        failures.append(
            PreflightFailure("checklist_unconfirmed", "the app-closing checklist was not confirmed")
        )
    if host is None:
        failures.append(PreflightFailure("host_unavailable", "no host sample (RAM/AC/scheme unreadable)"))
    else:
        ram = _number(host.free_ram_gib)
        if ram is None or ram < rules.min_ram_gib:
            shown = "unreadable" if ram is None else f"{ram:.2f} GiB"
            failures.append(
                PreflightFailure(
                    "ram_below_floor",
                    f"free RAM {shown} is below the registered {rules.min_ram_gib:g} GiB floor (§4 RAM)",
                )
            )
        if host.ac_online is not True:
            failures.append(
                PreflightFailure("ac_offline", f"not on AC power (ac_online={host.ac_online!r}; §4 Power)")
            )
        if (
            contract.platform == PLATFORM_LINUX
            and host.power_settings_sha256 != contract.power_settings_sha256
        ):
            # Amendment 5 4.5 rule 5: the Linux power hash is compared at preflight too (the GUID is gone).
            failures.append(
                PreflightFailure(
                    "power_settings_changed",
                    "power settings hash (profiles, cpufreq, powerd) differs from capture-pins "
                    "(Amendment 5 4.5)",
                )
            )
        if contract.platform == PLATFORM_LINUX and host.nvidia_powerd_state != contract.nvidia_powerd_state:
            failures.append(
                PreflightFailure(
                    "nvidia_powerd_changed",
                    f"nvidia-powerd is {host.nvidia_powerd_state!r}, not the registered "
                    f"{contract.nvidia_powerd_state!r} (Amendment 5 4.5)",
                )
            )
        if host.power_scheme_guid != contract.power_scheme_guid:
            failures.append(
                PreflightFailure(
                    "power_scheme_changed",
                    f"active power scheme {host.power_scheme_guid!r} is not the registered "
                    f"{contract.power_scheme_guid} (§4 Power)",
                )
            )
    if gpu is None:
        failures.append(PreflightFailure("gpu_unavailable", "no GPU sample (start temperature unreadable)"))
    else:
        if contract.platform == PLATFORM_LINUX:
            limit = _number(gpu.enforced_power_limit_w)
            if limit is None or round(limit, 2) != round(contract.power_default_limit_w, 2):
                shown = "unreadable" if limit is None else f"{limit:.2f} W"
                failures.append(
                    PreflightFailure(
                        "enforced_power_limit_changed",
                        f"enforced power limit {shown} is not the registered "
                        f"{contract.power_default_limit_w:.2f} W (Amendment 5 4.5, O5)",
                    )
                )
        temperature = _number(gpu.temperature_c)
        if temperature is None or temperature > rules.max_start_temperature_c:
            shown = "unreadable" if temperature is None else f"{temperature:g} C"
            failures.append(
                PreflightFailure(
                    "gpu_start_temperature_high",
                    f"start temperature {shown} exceeds the registered {rules.max_start_temperature_c:g} C "
                    "(§4 Cold starting temperature)",
                )
            )
    return failures


def preflight_preload(
    contract: PerfContract, gpu: GpuSample | None, model_absent: bool
) -> list[PreflightFailure]:
    """After unload: the model must be verified absent and memory.used inside the pre-load envelope."""
    rules, failures = contract.guards, []
    if not model_absent:
        failures.append(PreflightFailure("model_not_unloaded", "the model is still loaded after unload"))
    memory = None if gpu is None else gpu.memory_used_mib
    if type(memory) is not int or not rules.preload_memory_min_mib <= memory <= rules.preload_memory_max_mib:
        shown = f"{memory} MiB" if type(memory) is int else "unreadable"
        failures.append(
            PreflightFailure(
                "preload_vram_invalid",
                f"pre-load VRAM {shown} is outside the registered {rules.preload_memory_min_mib}-"
                f"{rules.preload_memory_max_mib} MiB (§4 Pre-load VRAM)",
            )
        )
    return failures


def format_failures(failures: list[PreflightFailure]) -> str:
    return "\n".join(f"PREFLIGHT FAILED (exit 2) [{f.code}]: {f.message}" for f in failures)


def parse_hardware(text: str, performance_mode: str | None) -> Hardware:
    """One GPU row, units as `MiB`/`W`. UNVERIFIED format (no owner fixture): unparsed fields stay None,
    so the core reports hardware_changed rather than accepting contract expectations."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    cells = [c.strip() for c in lines[0].split(",")] if len(lines) == 1 else []
    name = cells[0] if len(cells) == 5 and cells[0] else None
    driver = cells[1] if len(cells) == 5 and re.fullmatch(r"\d+(?:\.\d+)+", cells[1]) else None

    def unit(index, suffix, cast):
        if len(cells) != 5 or re.fullmatch(rf"\d+(?:\.\d+)? {suffix}", cells[index]) is None:
            return None
        return cast(cells[index].removesuffix(" " + suffix))

    return Hardware(
        name, driver, unit(2, "MiB", int), unit(3, "W", float), unit(4, "W", float), performance_mode
    )


def request_template(contract: PerfContract) -> dict:
    """The effective generate configuration minus the prompt (Gate 2 OllamaCollector body)."""
    return {
        "model": contract.model,
        "stream": contract.stream,
        "raw": contract.raw,
        "keep_alive": contract.keep_alive,
        "options": {
            "seed": contract.seed,
            "temperature": contract.temperature,
            "num_predict": contract.num_predict,
            "num_ctx": contract.num_ctx,
            "num_gpu": contract.num_gpu,
        },
    }


def client_config_sha256(contract: PerfContract) -> str:
    return document_sha256(request_template(contract))
