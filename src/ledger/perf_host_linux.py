"""Linux host sampler for the perf gate (Amendment 5 section 9 item 1; Run 9 5B).

One long-lived process: `python -m ledger.perf_host_linux [--period 1.0]` prints one JSON line per
period and never starts a child process (section 9 item 1). Every value comes from a file read or
a D-Bus call over an already-open socket:

| Field | Source | Amendment 5 |
|---|---|---|
| `ac_online` | `/sys/class/power_supply/ACAD/online` | 4.5 rule 1 |
| `power_profile` | power-profiles-daemon `ActiveProfile` (system bus) | 4.5 rule 2 |
| `platform_profile` | `/sys/firmware/acpi/platform_profile` | 4.5 rule 2 |
| `nvidia_powerd_state` | systemd `ActiveState` of `nvidia-powerd.service` (system bus) | 4.5, item 16 |
| `auto_power_profile_timer_state` | systemd `ActiveState` of `auto-power-profile.timer` | 4.5 rule 3 |
| `power_settings_sha256` | canonical JSON of the 4.5 rule 5 record | 4.5 rule 5 |
| `free_ram_gib` | `MemAvailable` (`MemFree`, swap recorded only) | 4.6 |
| `cpu_utilization_pct` | `/proc/stat` deltas, record only | audit:63-66 |
| `idle_input_s` | Mutter `IdleMonitor.GetIdletime` (session bus), report only | 4.7 |
| `foreground_process` | always null on Wayland | 4.7 |

The amendment left the per-sample `nvidia-powerd` source TO BE MEASURED and named a control-group
directory as the candidate (4.5 rule 2). This module reads systemd's own `ActiveState` over D-Bus
instead: the same answer `systemctl is-active` gives, without a process per sample. UNVERIFIED on the
owner's machine until `host-smoke`; the cgroup candidate is recorded alongside as
`nvidia_powerd_cgroup_present` so host-smoke can compare the two.

A value that cannot be read is null and named in `error`; it is never guessed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import socket
import struct
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

PPD_NAMES = (  # power-profiles-daemon renamed its bus name in 0.20; try the new one first.
    ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles"),
    ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"),
)
SYSTEMD = ("org.freedesktop.systemd1", "/org/freedesktop/systemd1")
POWERD_UNIT = "nvidia-powerd.service"
TIMER_UNIT = "auto-power-profile.timer"
MUTTER_IDLE = ("org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core")
GIB = 1024**3

LINUX_HOST_KEYS = frozenset(
    {
        "captured_at",
        "ac_online",
        "power_profile",
        "platform_profile",
        "nvidia_powerd_state",
        "nvidia_powerd_cgroup_present",
        "auto_power_profile_timer_state",
        "power_settings_sha256",
        "free_ram_gib",
        "mem_free_gib",
        "swap_total_gib",
        "swap_free_gib",
        "battery_status",
        "battery_capacity_pct",
        "cpu_utilization_pct",
        "idle_input_s",
        "foreground_process",
        "foreground_non_ascii",
        "error",
    }
)


# --- minimal D-Bus client (little-endian, method calls only) -----------------------------------
class DBusError(Exception):
    pass


def _pad(offset: int, align: int) -> int:
    return (-offset) % align


_ALIGN = {
    "y": 1,
    "b": 4,
    "n": 2,
    "q": 2,
    "i": 4,
    "u": 4,
    "x": 8,
    "t": 8,
    "d": 8,
    "s": 4,
    "o": 4,
    "g": 1,
    "v": 1,
    "a": 4,
    "(": 8,
    "{": 8,
    "h": 4,
}


def _split_signature(signature: str) -> list[str]:
    """Split a D-Bus signature into complete types."""
    types, i = [], 0
    while i < len(signature):
        j = _complete_type_end(signature, i)
        types.append(signature[i:j])
        i = j
    return types


def _complete_type_end(signature: str, i: int) -> int:
    c = signature[i]
    if c == "a":
        return _complete_type_end(signature, i + 1)
    if c in "({":
        close, depth, j = {"(": ")", "{": "}"}[c], 0, i
        while True:
            if signature[j] == c:
                depth += 1
            elif signature[j] == close:
                depth -= 1
                if depth == 0:
                    return j + 1
            j += 1
    if c not in _ALIGN:
        raise DBusError(f"unsupported signature {signature!r}")
    return i + 1


class _Writer:
    def __init__(self, start: int = 0):
        self.data, self.start = bytearray(), start

    @property
    def offset(self) -> int:
        return self.start + len(self.data)

    def align(self, n: int) -> None:
        self.data += b"\0" * _pad(self.offset, n)

    def write(self, kind: str, value) -> None:
        if kind == "y":
            self.data += struct.pack("<B", value)
        elif kind in "ub":
            self.align(4)
            self.data += struct.pack("<I", int(value))
        elif kind in "so":
            self.align(4)
            raw = value.encode("utf-8")
            self.data += struct.pack("<I", len(raw)) + raw + b"\0"
        elif kind == "g":
            raw = value.encode("ascii")
            self.data += struct.pack("<B", len(raw)) + raw + b"\0"
        elif kind == "v":
            signature, inner = value
            self.write("g", signature)
            self.write(signature, inner)
        elif kind.startswith("("):
            self.align(8)
            for sub, item in zip(_split_signature(kind[1:-1]), value, strict=True):
                self.write(sub, item)
        elif kind.startswith("a"):
            self.align(4)
            length_at = len(self.data)
            self.data += b"\0\0\0\0"
            element = kind[1:]
            self.align(_ALIGN[element[0]])
            begin = len(self.data)
            for item in value:
                self.write(element, item)
            struct.pack_into("<I", self.data, length_at, len(self.data) - begin)
        else:
            raise DBusError(f"cannot write {kind!r}")


class _Reader:
    def __init__(self, data: bytes, start: int = 0):
        self.data, self.pos = data, start

    def align(self, n: int) -> None:
        self.pos += _pad(self.pos, n)

    def take(self, n: int) -> bytes:
        if self.pos + n > len(self.data):
            raise DBusError("truncated message")
        chunk, self.pos = self.data[self.pos : self.pos + n], self.pos + n
        return chunk

    def read(self, kind: str):
        fixed = {
            "y": "<B",
            "n": "<h",
            "q": "<H",
            "i": "<i",
            "u": "<I",
            "b": "<I",
            "x": "<q",
            "t": "<Q",
            "d": "<d",
            "h": "<I",
        }
        if kind in fixed:
            self.align(struct.calcsize(fixed[kind]))
            value = struct.unpack(fixed[kind], self.take(struct.calcsize(fixed[kind])))[0]
            return bool(value) if kind == "b" else value
        if kind in "so":
            self.align(4)
            (length,) = struct.unpack("<I", self.take(4))
            value = self.take(length).decode("utf-8")
            self.take(1)
            return value
        if kind == "g":
            (length,) = struct.unpack("<B", self.take(1))
            value = self.take(length).decode("ascii")
            self.take(1)
            return value
        if kind == "v":
            signature = self.read("g")
            return self.read(signature)
        if kind.startswith("("):
            self.align(8)
            return tuple(self.read(sub) for sub in _split_signature(kind[1:-1]))
        if kind.startswith("a{"):
            items = self._array(kind[1:])
            return dict(items)
        if kind.startswith("a"):
            return self._array(kind[1:])
        if kind.startswith("{"):
            self.align(8)
            key_kind, value_kind = _split_signature(kind[1:-1])
            return (self.read(key_kind), self.read(value_kind))
        raise DBusError(f"cannot read {kind!r}")

    def _array(self, element: str) -> list:
        self.align(4)
        (length,) = struct.unpack("<I", self.take(4))
        self.align(_ALIGN[element[0]])
        end, items = self.pos + length, []
        while self.pos < end:
            items.append(self.read(element))
        return items


def encode_call(
    serial: int,
    destination: str,
    path: str,
    interface: str,
    member: str,
    signature: str = "",
    args: tuple = (),
) -> bytes:
    body = _Writer()
    for kind, value in zip(_split_signature(signature), args, strict=True):
        body.write(kind, value)
    fields = [(1, ("o", path)), (2, ("s", interface)), (3, ("s", member)), (6, ("s", destination))]
    if signature:
        fields.append((8, ("g", signature)))
    header = _Writer()
    for kind, value in (("y", ord("l")), ("y", 1), ("y", 0), ("y", 1)):
        header.write(kind, value)
    header.write("u", len(body.data))
    header.write("u", serial)
    header.write("a(yv)", fields)
    header.align(8)
    return bytes(header.data + body.data)


def decode_message(data: bytes) -> tuple[dict, list, int]:
    """Returns (header fields, body values, total length). Raises if `data` holds less."""
    if len(data) < 16:
        raise DBusError("truncated message")
    if data[0:1] != b"l":
        raise DBusError("big-endian messages are not supported")
    kind = data[1]
    body_length, serial, fields_length = struct.unpack("<III", data[4:16])
    end_fields = 16 + fields_length
    total = end_fields + _pad(end_fields, 8) + body_length
    if len(data) < total:
        raise DBusError("truncated message")
    reader = _Reader(data[:total])
    reader.pos = 12
    raw_fields = reader.read("a(yv)")
    fields = {code: value for code, value in raw_fields}
    reader.align(8)
    signature = fields.get(8, "")
    body = [reader.read(k) for k in _split_signature(signature)]
    return (
        {"type": kind, "serial": serial, **{f"field_{code}": value for code, value in fields.items()}},
        body,
        total,
    )


def _address_socket(address: str) -> socket.socket:
    for entry in address.split(";"):
        transport, _, params = entry.partition(":")
        if transport != "unix":
            continue
        values = dict(item.split("=", 1) for item in params.split(",") if "=" in item)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        if "path" in values:
            sock.connect(values["path"])
        elif "abstract" in values:
            sock.connect("\0" + values["abstract"])
        else:
            sock.close()
            continue
        return sock
    raise DBusError(f"no usable unix address in {address!r}")


@dataclass
class DBusConnection:
    """One authenticated connection; `call` is synchronous with a per-call timeout."""

    address: str
    timeout_s: float = 0.5
    sock: socket.socket | None = None
    serial: int = 0
    buffer: bytes = b""
    unique_name: str | None = None
    _uid: int = field(default_factory=os.getuid)

    def connect(self) -> DBusConnection:
        self.sock = _address_socket(self.address)
        self.sock.settimeout(self.timeout_s)
        self.sock.sendall(b"\0AUTH EXTERNAL " + str(self._uid).encode().hex().encode() + b"\r\n")
        reply = self._line()
        if not reply.startswith(b"OK "):
            raise DBusError("authentication refused")
        self.sock.sendall(b"BEGIN\r\n")
        (self.unique_name,) = self.call(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "Hello"
        )
        return self

    def _line(self) -> bytes:
        while b"\r\n" not in self.buffer:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise DBusError("connection closed")
            self.buffer += chunk
        line, _, self.buffer = self.buffer.partition(b"\r\n")
        return line

    def call(
        self, destination: str, path: str, interface: str, member: str, signature: str = "", args: tuple = ()
    ) -> list:
        if self.sock is None:
            raise DBusError("not connected")
        self.serial += 1
        serial = self.serial
        self.sock.sendall(encode_call(serial, destination, path, interface, member, signature, args))
        deadline = time.monotonic() + self.timeout_s
        while True:
            try:
                header, body, used = decode_message(self.buffer)
            except DBusError as exc:
                if str(exc) != "truncated message":
                    raise
                if time.monotonic() > deadline:
                    raise DBusError("timeout") from None
                chunk = self.sock.recv(65536)
                if not chunk:
                    raise DBusError("connection closed") from None
                self.buffer += chunk
                continue
            self.buffer = self.buffer[used:]
            if header.get("field_5") != serial:  # Signals and other replies are skipped.
                continue
            if header["type"] == 3:
                raise DBusError(f"{header.get('field_4', 'error')}: {body[0] if body else ''}")
            return body

    def get_property(self, destination: str, path: str, interface: str, name: str):
        (value,) = self.call(
            destination, path, "org.freedesktop.DBus.Properties", "Get", "ss", (interface, name)
        )
        return value

    def close(self) -> None:
        if self.sock is not None:
            self.sock.close()
            self.sock = None


def systemd_unit_path(unit: str) -> str:
    """systemd's object-path escaping: every byte outside [A-Za-z0-9] becomes _xx."""
    escaped = "".join(c if c.isascii() and c.isalnum() else f"_{ord(c):02x}" for c in unit)
    return f"/org/freedesktop/systemd1/unit/{escaped}"


# --- file sources --------------------------------------------------------------------------------
def _read(root: Path, path: str) -> str:
    return (root / path.lstrip("/")).read_text(encoding="utf-8").strip()


def read_meminfo(root: Path) -> dict[str, int]:
    values = {}
    for line in _read(root, "/proc/meminfo").splitlines():
        name, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            values[name] = int(parts[0]) * 1024  # kB in /proc/meminfo means KiB.
    return values


def read_cpu_times(root: Path) -> tuple[int, int]:
    """(idle incl. iowait, total) jiffies from the aggregate `cpu` line of /proc/stat."""
    for line in _read(root, "/proc/stat").splitlines():
        if line.startswith("cpu "):
            values = [int(v) for v in line.split()[1:]]
            idle = values[3] + (values[4] if len(values) > 4 else 0)
            return idle, sum(values[:8])
    raise ValueError("no aggregate cpu line")


def read_cpufreq(root: Path) -> dict:
    """4.5 rule 5 inputs: scaling driver and the distinct governor/EPP values across policies."""
    base = root / "sys/devices/system/cpu/cpufreq"
    policies = sorted(p for p in base.glob("policy*") if p.is_dir())
    if not policies:
        raise ValueError("no cpufreq policies")
    drivers = {(p / "scaling_driver").read_text(encoding="utf-8").strip() for p in policies}
    if len(drivers) != 1:
        raise ValueError("cpufreq policies disagree on the scaling driver")
    governors = {(p / "scaling_governor").read_text(encoding="utf-8").strip() for p in policies}
    epp = {(p / "energy_performance_preference").read_text(encoding="utf-8").strip() for p in policies}
    return {"scaling_driver": drivers.pop(), "scaling_governors": sorted(governors), "epp": sorted(epp)}


def power_settings_record(
    power_profile: str, platform_profile: str, choices: str, cpufreq: dict, powerd_state: str
) -> dict:
    """Amendment 5 4.5 rule 5. `scaling_max_freq` is excluded (Dynamic Boost writes it under load)."""
    return {
        "daemon_profile": power_profile,
        "platform_profile": platform_profile,
        "platform_profile_choices": choices,
        "scaling_driver": cpufreq["scaling_driver"],
        "scaling_governors": cpufreq["scaling_governors"],
        "energy_performance_preferences": cpufreq["epp"],
        "nvidia_powerd_state": powerd_state,
    }


def power_settings_sha256(record: dict) -> str:
    """SHA-256 of canonical JSON: sorted keys, UTF-8, no trailing newline (4.5 rule 5)."""
    text = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- the sampler ---------------------------------------------------------------------------------
class LinuxHostSampler:
    def __init__(
        self,
        root: Path = Path("/"),
        system_bus: DBusConnection | None = None,
        session_bus: DBusConnection | None = None,
        clock=time.time,
    ):
        self.root, self.system_bus, self.session_bus, self.clock = root, system_bus, session_bus, clock
        self._cpu: tuple[int, int] | None = None

    def _system(self, label, errors, fn):
        if self.system_bus is None:
            errors.append(f"{label}: no system bus")
            return None
        try:
            return fn(self.system_bus)
        except (DBusError, OSError) as exc:
            errors.append(f"{label}: {exc}")
            return None

    def power_profile(self, errors: list) -> str | None:
        def get(bus):
            failures = []
            for name, path in PPD_NAMES:
                try:
                    return bus.get_property(name, path, name, "ActiveProfile")
                except DBusError as exc:
                    failures.append(str(exc))
            raise DBusError("; ".join(failures))

        return self._system("power_profile", errors, get)

    def unit_state(self, unit: str, errors: list) -> str | None:
        return self._system(
            unit,
            errors,
            lambda bus: bus.get_property(
                SYSTEMD[0], systemd_unit_path(unit), "org.freedesktop.systemd1.Unit", "ActiveState"
            ),
        )

    def idle_input_s(self) -> float | None:
        if self.session_bus is None:
            return None
        try:
            (ms,) = self.session_bus.call(
                MUTTER_IDLE[0], MUTTER_IDLE[1], "org.gnome.Mutter.IdleMonitor", "GetIdletime"
            )
            return ms / 1000.0
        except (DBusError, OSError, ValueError):
            return None  # 4.7: if the call fails the field is null.

    def sample(self) -> dict:
        errors: list[str] = []

        def attempt(label, fn):
            try:
                return fn()
            except (OSError, ValueError, KeyError, IndexError) as exc:
                errors.append(f"{label}: {type(exc).__name__}")
                return None

        ac = attempt("ac", lambda: _read(self.root, "/sys/class/power_supply/ACAD/online"))
        platform = attempt(
            "platform_profile", lambda: _read(self.root, "/sys/firmware/acpi/platform_profile")
        )
        choices = attempt(
            "platform_profile_choices",
            lambda: _read(self.root, "/sys/firmware/acpi/platform_profile_choices"),
        )
        cpufreq = attempt("cpufreq", lambda: read_cpufreq(self.root))
        meminfo = attempt("meminfo", lambda: read_meminfo(self.root)) or {}
        battery_status = attempt("battery", lambda: _read(self.root, "/sys/class/power_supply/BAT1/status"))
        capacity = attempt("battery", lambda: int(_read(self.root, "/sys/class/power_supply/BAT1/capacity")))
        cpu = attempt("cpu", lambda: read_cpu_times(self.root))
        cpu_pct = None
        if cpu is not None and self._cpu is not None and cpu[1] > self._cpu[1]:
            cpu_pct = round(100.0 * (1 - (cpu[0] - self._cpu[0]) / (cpu[1] - self._cpu[1])), 3)
        self._cpu = cpu or self._cpu
        profile = self.power_profile(errors)
        powerd = self.unit_state(POWERD_UNIT, errors)
        timer = self.unit_state(TIMER_UNIT, errors)
        cgroup = (self.root / "sys/fs/cgroup/system.slice" / POWERD_UNIT).is_dir()
        settings = None
        if None not in (profile, platform, choices, cpufreq, powerd):
            settings = power_settings_sha256(
                power_settings_record(profile, platform, choices, cpufreq, powerd)
            )

        def gib(name):
            return None if name not in meminfo else round(meminfo[name] / GIB, 4)

        if "MemAvailable" not in meminfo:
            errors.append("meminfo: MemAvailable missing")
        return {
            "captured_at": datetime.fromtimestamp(self.clock(), UTC).isoformat(),
            "ac_online": None if ac not in ("0", "1") else ac == "1",
            "power_profile": profile,
            "platform_profile": platform,
            "nvidia_powerd_state": powerd,
            "nvidia_powerd_cgroup_present": cgroup,
            "auto_power_profile_timer_state": timer,
            "power_settings_sha256": settings,
            "free_ram_gib": gib("MemAvailable"),
            "mem_free_gib": gib("MemFree"),
            "swap_total_gib": gib("SwapTotal"),
            "swap_free_gib": gib("SwapFree"),
            "battery_status": battery_status,
            "battery_capacity_pct": capacity,
            "cpu_utilization_pct": cpu_pct,
            "idle_input_s": self.idle_input_s(),
            "foreground_process": None,  # 4.7: GNOME/Wayland refuses both routes.
            "foreground_non_ascii": False,
            "error": "; ".join(errors) or None,
        }


def _connect(address: str | None) -> DBusConnection | None:
    if not address:
        return None
    try:
        return DBusConnection(address).connect()
    except (DBusError, OSError):
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Linux host sampler (perf gate, Amendment 5).")
    parser.add_argument("--period", type=float, default=1.0)
    parser.add_argument("--count", type=int, default=0, help="stop after N samples (0 = until killed)")
    args = parser.parse_args(argv)
    if not math.isfinite(args.period) or args.period <= 0:
        parser.error("--period must be positive")
    system = _connect(os.environ.get("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/run/dbus/system_bus_socket"))
    session = _connect(os.environ.get("DBUS_SESSION_BUS_ADDRESS"))
    sampler, emitted, next_at = LinuxHostSampler(system_bus=system, session_bus=session), 0, time.monotonic()
    try:
        while args.count == 0 or emitted < args.count:
            print(json.dumps(sampler.sample(), sort_keys=True, ensure_ascii=True), flush=True)
            emitted += 1
            next_at += args.period
            time.sleep(max(0.0, next_at - time.monotonic()))
    except (KeyboardInterrupt, BrokenPipeError):
        return 0
    finally:
        for bus in (system, session):
            if bus is not None:
                bus.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())


def parse_linux_host_line(line: str, received_at: float):
    """The Linux host channel's parse path (LoopReader): exactly LINUX_HOST_KEYS, else unreadable.

    Guard fields map onto HostSample as on Windows (`ac_online`, `power_settings_sha256`, which on
    Linux covers both profile strings and the powerd state per 4.5 rule 5, `free_ram_gib`) plus
    `nvidia_powerd_state` (section 9 item 16). `power_scheme_guid` is None, as in a Linux contract.
    GPU process identity and competing load come from the pmon channel (4.9), so the Windows engine
    fields stay empty and `counters_readable` is True; a missing guard value still fails its own
    guard (AC, RAM, power hash, powerd), and record-only failures (battery, idle) decide nothing.
    """
    from ledger.perf_collector import strict_json  # noqa: PLC0415 - keep the sampler process light.
    from ledger.perf_gate import HostSample, InvalidMeasurement  # noqa: PLC0415

    if not line.strip():
        return None
    try:
        raw = strict_json(line)
    except ValueError as exc:
        raise InvalidMeasurement("host_line_unreadable") from exc
    if not isinstance(raw, dict) or set(raw) != LINUX_HOST_KEYS:
        raise InvalidMeasurement("host_line_shape_unreadable")
    sample = HostSample(
        received_at,
        raw["ac_online"],
        None,
        raw["power_settings_sha256"],
        raw["free_ram_gib"],
        (),
        (),
        True,
        raw["cpu_utilization_pct"],
        raw["nvidia_powerd_state"],
    )
    idle = raw["idle_input_s"]
    raw["idle_input_s"] = idle if type(idle) in (int, float) and math.isfinite(idle) and idle >= 0 else None
    raw["foreground_process"], raw["foreground_non_ascii"] = None, False
    return sample, raw


def linux_host_argv() -> tuple[str, ...]:
    """The long-lived sampler process: this interpreter, this module, the registered 1 s period."""
    return (sys.executable, "-m", "ledger.perf_host_linux", "--period", "1.0")
