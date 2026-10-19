"""Run 8B Gate 4 shared preflight and owner checklist; pure checks, no I/O on import.

Every bound comes from the contract's GuardParameters (pre-registration §4),
never from this module: free RAM >= min_ram_gib, AC online, registered power
scheme GUID, start temperature <= max_start_temperature_c, and pre-load
`memory.used` within [preload_memory_min_mib, preload_memory_max_mib] with the
model verified absent. Any failure is exit 2 with a message naming the guard.
The owner, not the coding agent, closes apps and confirms the checklist.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass

from ledger.perf_contract import PerfContract
from ledger.perf_evidence import document_sha256
from ledger.perf_gate import GpuSample, Hardware, HostSample

# Pre-registration §4 owner pre-run checklist, in its own words where possible.
APP_CHECKLIST = (
    "Save work and close optional ChatGPT/Claude/Codex, WhatsApp, browser/Edge WebView hosts, "
    "Rainmeter and other GPU-using desktop apps.",
    "Record the fan/performance mode BEFORE closing optional Acer UI apps; do not stop required "
    "control services.",
    "No competing compute/3D/video work, no concurrent tests, builds or judge runs.",
    "The laptop is on AC power with the registered power scheme active.",
)

HARDWARE_QUERY = (
    "nvidia-smi",
    "--query-gpu=name,driver_version,memory.total,power.default_limit,power.max_limit",
    "--format=csv,noheader",
)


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
