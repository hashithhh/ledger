"""Linux preflights, pins and process snapshot for the perf gate (Amendment 5; Run 9 5B).

Preflight and capture-pins may run a command once (section 9 item 1 forbids a process per *sample*,
not per preflight). Every reading here is either a file read or one fixed argument vector passed to
an injectable `runner`, so the dry run and the tests never touch the machine.

Sections: 4.1 kernel; 4.2 server settings and executable pins (section 9 item 19); 4.4 driver
module string; 4.5 rule 3 and item 16 unit states; 4.8 process snapshot and deny list; 4.9
compute-apps readings.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

KERNEL_RELEASE = "proc/sys/kernel/osrelease"
DRIVER_MODULE = "proc/driver/nvidia/version"
OLLAMA_BIN = "/usr/local/bin/ollama"
LLAMA_SERVER = "/usr/local/lib/ollama/llama-server"
BACKEND_DIR = "/usr/local/lib/ollama"
TIMER_UNIT = "auto-power-profile.timer"
POWERD_UNIT = "nvidia-powerd.service"
JOURNAL_ARGV = ("journalctl", "-u", "ollama.service", "-b", "0", "-o", "short-iso", "--no-pager")
# The probe's own query (loaded-probe.sh:33), header included, so the reading has the verified shape
# of compute-apps-*.csv.
COMPUTE_APPS_ARGV = (
    "nvidia-smi",
    "--query-compute-apps=timestamp,pid,process_name,used_gpu_memory",
    "--format=csv",
)
COMPUTE_APPS_HEADER = ("timestamp", "pid", "process_name", "used_gpu_memory [MiB]")
CLOSED_PROCESSES_LINUX = Path(__file__).with_name("perf_closed_processes_linux.json")
LINUX_CLOSED_FORMAT = "ledger-perf-closed-processes-linux/v1"
_SETTINGS_RE = re.compile(r'msg="server config" env="(map\[.*\])"\s*$')
_CHUNK = 1 << 20


def unit_state_argv(unit: str) -> tuple[str, ...]:
    return ("systemctl", "is-active", unit)


def _read(root: Path, relative: str) -> str:
    return (root / relative).read_text(encoding="utf-8").strip()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_sha256(value) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- 4.2 executable pins ------------------------------------------------------------------------
def directory_record(directory: Path) -> dict:
    """Every entry under `directory`, without following links: files by SHA-256, links by target."""
    entries = {}
    for current, dirs, files in os.walk(directory, followlinks=False):
        dirs.sort()
        base = Path(current)
        for name in sorted(files) + sorted(d for d in dirs if (base / d).is_symlink()):
            path = base / name
            relative = path.relative_to(directory).as_posix()
            entries[relative] = "symlink:" + os.readlink(path) if path.is_symlink() else file_sha256(path)
    if not entries:
        raise ValueError(f"{directory} is empty or unreadable")
    return entries


def executable_pins_record(root: Path = Path("/")) -> dict:
    """Section 9 item 19: the server binary, the runner that holds the GPU, and the backend directory."""

    def local(path: str) -> Path:
        return root / path.lstrip("/")

    backend = directory_record(local(BACKEND_DIR))
    return {
        OLLAMA_BIN: file_sha256(local(OLLAMA_BIN)),
        LLAMA_SERVER: file_sha256(local(LLAMA_SERVER)),
        "backend_dir": {"path": BACKEND_DIR, "files": len(backend), "sha256": canonical_sha256(backend)},
    }


def executable_pins_sha256(record: dict) -> str:
    return canonical_sha256(record)


# --- 4.2 server settings ------------------------------------------------------------------------
def server_settings_line(journal: str) -> str:
    """The logged settings map of the *latest* server start in this boot's journal."""
    found = [m.group(1) for line in journal.splitlines() if (m := _SETTINGS_RE.search(line.rstrip()))]
    if not found:
        raise ValueError("server_settings_unreadable: no 'server config' line for ollama.service this boot")
    return found[-1]


def parse_settings_map(text: str) -> dict[str, str]:
    """Record-only view of Go's `map[K:V K:V]` (values may hold bracketed, spaced lists)."""
    if not (text.startswith("map[") and text.endswith("]")):
        raise ValueError("server_settings_unreadable: not a map")
    body, items, depth, current = text[4:-1], [], 0, ""
    for char in body:
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
        if char == " " and depth == 0:
            if current:
                items.append(current)
            current = ""
        else:
            current += char
    if current:
        items.append(current)
    settings = {}
    for item in items:
        key, sep, value = item.partition(":")
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) or key in settings:
            raise ValueError("server_settings_unreadable: entry")
        settings[key] = value
    return settings


def server_settings_sha256(settings_map: str) -> str:
    """4.2: the hash of the settings map exactly as the server logged it (no re-serialisation)."""
    return hashlib.sha256(settings_map.encode("utf-8")).hexdigest()


# --- 4.8 processes and deny list ----------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class LinuxProcess:
    pid: int
    exe: str | None  # Basename of /proc/<pid>/exe; None when unreadable (another user, kernel thread).
    comm: str | None  # /proc/<pid>/comm, at most 15 characters.
    ppid: int | None


def process_snapshot(root: Path = Path("/")) -> list[LinuxProcess]:
    processes = []
    for entry in (root / "proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            exe = os.path.basename(os.readlink(entry / "exe"))
        except OSError:
            exe = None
        try:
            comm = (entry / "comm").read_text(encoding="utf-8").rstrip("\n")
        except OSError:
            continue  # The process exited between listing and reading.
        try:
            stat = (entry / "stat").read_text(encoding="utf-8")
            ppid = int(stat[stat.rindex(")") + 2 :].split()[1])
        except (OSError, ValueError, IndexError):
            ppid = None
        processes.append(LinuxProcess(int(entry.name), exe, comm, ppid))
    return sorted(processes, key=lambda p: p.pid)


def ancestor_names(processes: list[LinuxProcess], pid: int) -> set[str]:
    """The measuring process and its ancestors (interpreter, shell, terminal): never deniable (4.8)."""
    by_pid, names, seen = {p.pid: p for p in processes}, set(), set()
    while pid in by_pid and pid not in seen:
        seen.add(pid)
        process = by_pid[pid]
        names.update(n for n in (process.exe, process.comm) if n)
        if process.ppid is None:
            break
        pid = process.ppid
    return names


def never_deniable(name: str, protected: set[str]) -> bool:
    return name.startswith("ollama") or name == "llama-server" or name in protected


def matches(entry: dict, process: LinuxProcess) -> bool:
    """4.8: equals the exe basename, or where exe is unreadable equals comm. Case-sensitive."""
    if process.exe is not None:
        return entry["exe_basename"] == process.exe
    return entry["comm"] is not None and entry["comm"] == process.comm


def closed_process_config_linux(*, require_reviewed: bool = False, closed_file: Path | None = None) -> dict:
    """The hashed Linux deny list. PROPOSED (even empty) is accepted only for dry runs and rehearsals."""
    try:
        document = json.loads((closed_file or CLOSED_PROCESSES_LINUX).read_text(encoding="utf-8"))
        if (
            document["format"] != LINUX_CLOSED_FORMAT
            or document["status"] not in {"PROPOSED", "OWNER_REVIEWED"}
            or not isinstance(document["processes"], list)
        ):
            raise ValueError("shape")
        for entry in document["processes"]:
            exe, comm = entry["exe_basename"], entry["comm"]
            if not isinstance(exe, str) or not exe or "/" in exe:
                raise ValueError("exe_basename")
            if comm is not None and (not isinstance(comm, str) or not comm or len(comm) > 15):
                raise ValueError("comm")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError("closed_processes_unreadable: review the hashed Linux deny file") from exc
    for entry in document["processes"]:
        if never_deniable(entry["exe_basename"], set()) or (
            entry["comm"] and never_deniable(entry["comm"], set())
        ):
            raise ValueError("closed_processes_invalid: ollama* and llama-server must never be denied")
    if document["status"] == "OWNER_REVIEWED" and not document["processes"]:
        raise ValueError("closed_processes_invalid: an OWNER_REVIEWED list cannot be empty")
    if document["status"] == "PROPOSED":
        if require_reviewed:
            raise ValueError(
                "closed_processes_unreviewed: build the Linux deny list from a closed-app check, set "
                "status to OWNER_REVIEWED, then rebuild manifests"
            )
        print("WARNING: Linux deny-list status PROPOSED; accepted only for dry runs/rehearsals", flush=True)
    return document


def closed_processes_running(document: dict, processes: list[LinuxProcess], self_pid: int) -> list[str]:
    protected = ancestor_names(processes, self_pid)
    running = []
    for entry in document["processes"]:
        if never_deniable(entry["exe_basename"], protected):
            continue  # A generic name equal to the runner's interpreter or shell never refuses the runner.
        if any(matches(entry, p) for p in processes):
            running.append(entry["exe_basename"])
    return sorted(set(running))


# --- preflights ---------------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class LinuxPreflightFailure:
    code: str
    message: str


def preflight_linux_platform(
    contract, *, runner, root: Path = Path("/"), rehearsal: bool = False
) -> tuple[list[LinuxPreflightFailure], dict]:
    """4.1, 4.2, 4.4, 4.5 rule 3, item 16 and item 19. Returns (failures, record).

    An unpinned executable or settings hash refuses a real run and is recorded in a rehearsal, as
    the existing model-export pin is handled (`perf_protocol`).
    """
    failures, record = [], {}

    def fail(code, message):
        failures.append(LinuxPreflightFailure(code, message + " (Amendment 5)"))

    try:
        kernel = _read(root, KERNEL_RELEASE)
    except OSError:
        kernel = None
    record["kernel_release"] = kernel
    if kernel != contract.kernel_release:
        fail("kernel_changed", f"kernel {kernel!r} is not the registered {contract.kernel_release!r} (4.1)")
    try:
        module = _read(root, DRIVER_MODULE)
    except OSError:
        module = None
    record["driver_module"] = module
    if module is None or f" {contract.driver_version} " not in f" {module} ":
        fail("driver_module_changed", f"kernel module string lacks {contract.driver_version} (4.4)")
    for unit, code, expected in (
        (TIMER_UNIT, "auto_power_profile_timer_active", "inactive"),
        (POWERD_UNIT, "nvidia_powerd_changed", contract.nvidia_powerd_state),
    ):
        try:
            state = runner(unit_state_argv(unit), timeout=3.0).stdout.strip()
        except OSError:
            state = None
        record[unit] = state
        if state != expected:
            fail(code, f"`systemctl is-active {unit}` printed {state!r}, not {expected!r} (4.5)")
    for name, reader, pinned in (
        (
            "executable_pins_sha256",
            lambda: executable_pins_sha256(executable_pins_record(root)),
            contract.executable_pins_sha256,
        ),
        (
            "server_settings_sha256",
            lambda: server_settings_sha256(
                server_settings_line(runner(JOURNAL_ARGV, timeout=10.0).stdout or "")
            ),
            contract.server_settings_sha256,
        ),
    ):
        try:
            observed = reader()
        except (OSError, ValueError) as exc:
            observed = None
            record[name + "_error"] = str(exc)
        record[name] = observed
        if observed is None:
            fail(name.removesuffix("_sha256") + "_unreadable", f"{name} could not be read (4.2)")
        elif pinned is None:
            if not rehearsal:
                fail(name.removesuffix("_sha256") + "_unpinned", f"{name} is not pinned; run capture-pins")
        elif observed != pinned:
            fail(
                name.removesuffix("_sha256") + "_changed", f"{name} differs from capture-pins (4.2, item 19)"
            )
    return failures, record


def compute_apps(runner) -> list[tuple[int, str]]:
    completed = runner(COMPUTE_APPS_ARGV, timeout=3.0)
    if completed.returncode:
        raise ValueError("compute_apps_unreadable")
    lines = [line for line in (completed.stdout or "").splitlines() if line.strip()]
    if not lines or tuple(c.strip() for c in lines[0].split(",")) != COMPUTE_APPS_HEADER:
        raise ValueError("compute_apps_unreadable")
    rows = []
    for line in lines[1:]:
        cells = [c.strip() for c in line.split(",")]
        if len(cells) != 4 or not cells[1].isdigit():
            raise ValueError("compute_apps_unreadable")
        rows.append((int(cells[1]), cells[2]))
    return rows


def compute_apps_issue(runner, *, loaded: bool) -> str | None:
    """4.9: nothing with the model absent; only Ollama's llama-server once loaded (after load, at end)."""
    try:
        rows = compute_apps(runner)
    except (OSError, ValueError):
        return "compute_apps_unreadable"
    if not loaded:
        return "compute_apps_present" if rows else None
    if not rows or any(name != LLAMA_SERVER for _, name in rows):
        return "compute_apps_unexpected"
    return None


# --- owner smokes: what Amendment 5 left TO BE MEASURED (report only, never a guard) ------------
# NVML clocks-event-reason bits (nvmlClocksEventReason*; UNVERIFIED that 595.99.02 maps the named
# CSV fields onto these bits, which is exactly what gpu-smoke reports).
REASON_BITS = {
    "gpu_idle": 0x1,
    "applications_clocks_setting": 0x2,
    "sw_power_cap": 0x4,
    "hw_slowdown": 0x8,
    "sync_boost": 0x10,
    "sw_thermal_slowdown": 0x20,
    "hw_thermal_slowdown": 0x40,
    "hw_power_brake_slowdown": 0x80,
}


def named_reason_agreement(readings) -> dict:
    """A5 4.12: do the named fields agree with the raw mask? Per field: agree / disagree / unreadable."""
    summary = {name: {"agree": 0, "disagree": 0, "unreadable": 0} for name in REASON_BITS}
    for reading in readings:
        bits = getattr(reading, "throttle_bits", None)
        raw = getattr(reading, "raw", {}) or {}
        for name, bit in REASON_BITS.items():
            value = raw.get("clocks_event_reasons." + name)
            if type(bits) is not int or value not in ("Active", "Not Active"):
                summary[name]["unreadable"] += 1
            elif (value == "Active") == bool(bits & bit):
                summary[name]["agree"] += 1
            else:
                summary[name]["disagree"] += 1
    return summary


def linux_host_smoke_summary(details: list[dict], processes: list) -> dict:
    """A5 4.5 rule 2, 4.7, 4.8: the values host-smoke exists to measure."""

    def distinct(key):
        return sorted({json.dumps(d.get(key)) for d in details})

    powerd_pairs = sorted(
        {(d.get("nvidia_powerd_state"), d.get("nvidia_powerd_cgroup_present")) for d in details}, key=str
    )
    commands = {}
    for row in processes:
        entry = commands.setdefault(
            row.command, {"rows": 0, "types": set(), "ollama": set(), "numeric_sm": 0}
        )
        entry["rows"] += 1
        entry["types"].add(row.type)
        entry["ollama"].add(row.is_ollama)
        entry["numeric_sm"] += type(row.sm_pct) is int
    return {
        "host_samples": len(details),
        "ac_online": distinct("ac_online"),
        "power_profile": distinct("power_profile"),
        "platform_profile": distinct("platform_profile"),
        "auto_power_profile_timer_state": distinct("auto_power_profile_timer_state"),
        "power_settings_sha256": distinct("power_settings_sha256"),
        # TO BE MEASURED (4.5 rule 2): does the D-Bus ActiveState agree with the cgroup candidate?
        "nvidia_powerd_state_vs_cgroup": [list(pair) for pair in powerd_pairs],
        "idle_input_readable": sum(d.get("idle_input_s") is not None for d in details),
        "errors": sorted({d.get("error") for d in details if d.get("error")}),
        # TO BE MEASURED (4.8): identity of every GPU process, and whether its cgroup was readable.
        "gpu_processes": {
            name: {
                "rows": v["rows"],
                "types": sorted(v["types"]),
                "is_ollama": sorted(v["ollama"], key=str),
                "numeric_sm_rows": v["numeric_sm"],
            }
            for name, v in sorted(commands.items())
        },
    }
