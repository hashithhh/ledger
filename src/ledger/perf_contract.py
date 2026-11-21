"""Immutable performance contract identity; no I/O or baseline inferred from fixtures.

Defaults: the Linux registration, docs/results/perf-gate-amendment-5-linux.md
(APPROVED 2026-11-11, approval commit 192c251), over the approved
docs/results/perf-gate-preregistration.md sections 3--5 (text 5892565, approval
record 852e000). Values obtained later from L8 or at capture-pins remain None.

Two snapshot shapes exist and never mix. The Windows shape is the one every
contract had before Amendment 5 (it carries `power_scheme_guid`); it is built
by `PerfContract.windows()`, serialises exactly as before and keeps its hash, so
retained snapshots load unchanged. The Linux shape drops `power_scheme_guid` and
adds the Amendment 5 section 9 item 2 fields. Which shape a contract has is
decided by `power_scheme_guid` alone; no platform value enters the identity.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass, field, fields

PLATFORM_LINUX = "linux"
PLATFORM_WINDOWS = "windows"
# Amendment 5 section 9 item 2: fields the Linux shape adds. A Windows-shape contract leaves them
# None and its snapshot does not contain them.
LINUX_FIELDS = frozenset(
    {
        "kernel_release",
        "ac_supply",
        "power_profile",
        "platform_profile",
        "nvidia_powerd_state",
        "model_store_pins",
        "server_settings_sha256",
        "executable_pins_sha256",
    }
)
WINDOWS_FIELDS = frozenset({"power_scheme_guid"})
LINUX_GUARD_FIELDS = frozenset({"preload_settle_s"})


def readable_text(value: object) -> bool:
    if (
        not isinstance(value, str)
        or not value.strip()
        or value.strip() in {"N/A", "[N/A]"}
        or "\x00" in value
    ):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _text(value: object, name: str) -> None:
    if not readable_text(value):
        raise ValueError(f"{name} must be readable text")


def _integer(value: object, name: str, minimum: int = 0) -> None:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")


def _number(value: object, name: str, minimum: float = 0) -> float:
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be a finite number")
    try:
        result = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not math.isfinite(result) or result < minimum:
        raise ValueError(f"{name} must be a finite number >= {minimum}")
    return 0.0 if result == 0 else result


def _digest(value: object, name: str) -> None:
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError(f"{name} must be a lowercase SHA-256 digest")


@dataclass(frozen=True, slots=True)
class Residency:
    """Exact reported Ollama fields, not whole-GPU allocation or inferred tolerance.

    The collector must preserve one pinned representation for both freezing and
    replay. API-to-CLI split/size normalization is UNVERIFIED here (Gate 2).
    No value, including the pilot's GPU split/size, is supplied by default.
    """

    processor_split: str
    model_size: str

    def __post_init__(self) -> None:
        _text(self.processor_split, "processor_split")
        _text(self.model_size, "model_size")


@dataclass(frozen=True, slots=True)
class MemoryInterval:
    """A separately approved whole-GPU suspicion interval; never residency."""

    min_mib: int
    max_mib: int

    def __post_init__(self) -> None:
        _integer(self.min_mib, "min_mib")
        _integer(self.max_mib, "max_mib")
        if self.min_mib > self.max_mib:
            raise ValueError("memory interval is reversed")


@dataclass(frozen=True, slots=True)
class GuardParameters:
    """Registered bounds: pre-registration section 4 as changed by Amendment 5, not fixtures.

    Amendment 5: no pre-load lower bound (0) and at most 64 MiB (4.10), judged after
    `preload_settle_s` of consecutive in-bound samples (4.10 settle rule, O2); memory clock
    8,001 MHz (4.11). The Windows values (400-900 MiB, 8,201 MHz, no settle span) are
    `WINDOWS_GUARDS`.
    """

    min_ram_gib: float = 3.0
    max_start_temperature_c: float = 40.0
    max_temperature_c: float = 70.0
    preload_memory_min_mib: int = 0
    preload_memory_max_mib: int = 64
    memory_clock_mhz: int = 8001
    gpu_period_s: float = 0.25
    host_period_s: float = 1.0
    max_gpu_gap_s: float = 2.0
    max_host_gap_s: float = 3.0
    delayed_gpu_gap_s: float = 1.0
    max_delayed_gpu_fraction: float = 0.01
    busy_threshold_pct: float = 5.0
    busy_consecutive_samples: int = 2
    idle_check_s: float = 10.0
    idle_settle_s: float = 2.0
    clock_edge_exclusion_s: float = 1.0
    warmup_min_s: float = 90.0
    warmup_min_requests: int = 6
    warmup_window_requests: int = 3
    warmup_max_requests: int = 30
    warmup_max_s: float = 300.0
    warmup_cv_max_pct: float = 1.0
    warmup_mean_drift_max_pct: float = 1.0
    warmup_temperature_drift_max_c: float = 2.0
    request_timeout_s: float = 120.0
    scored_min_s_exclusive: float = 45.0
    preload_settle_s: float = 2.0

    def __post_init__(self) -> None:
        for f in fields(self):
            value = getattr(self, f.name)
            if type(f.default) is int:
                # Amendment 5 section 9 item 3: only the pre-load minimum may be 0 ("no lower bound").
                _integer(value, f.name, 0 if f.name == "preload_memory_min_mib" else 1)
            else:
                object.__setattr__(self, f.name, _number(value, f.name))
        if not 0 <= self.max_delayed_gpu_fraction <= 1:
            raise ValueError("gap budget must be a fraction")
        if self.preload_memory_min_mib > self.preload_memory_max_mib:
            raise ValueError("preload memory interval is reversed")
        if self.warmup_min_requests < 2 * self.warmup_window_requests:
            raise ValueError("warmup requires two complete nonoverlapping windows")
        if self.warmup_max_requests < self.warmup_min_requests or self.warmup_max_s < self.warmup_min_s:
            raise ValueError("warmup limits are reversed")
        if self.idle_settle_s >= self.idle_check_s:
            raise ValueError("idle check has no settled samples")


# The pre-Amendment-5 registered bounds (prereg:321, :342, :398-402). The Windows settle rule is
# "first fresh in-envelope sample", which is a zero-length span.
WINDOWS_GUARDS = GuardParameters(
    preload_memory_min_mib=400, preload_memory_max_mib=900, memory_clock_mhz=8201, preload_settle_s=0.0
)


@dataclass(frozen=True, slots=True)
class PerfContract:
    """A hashable contract, including both arms, provenance and eventual L8 bindings.

    Construction/hashability does not assert approval or observability. Replay
    refuses an unbound contract. A changed pin produces a different identity;
    future case snapshots must retain the complete payload plus this digest.

    Defaults are Amendment 5 (Linux): 4.1 kernel, 4.2 Ollama, 4.3 judge digest, 4.4 driver,
    4.5 power identity and `nvidia-powerd`, section 6 registration reference. The model-store
    pins (4.3) and the server-settings hash (4.2) are read at capture-pins and stay None here.
    """

    registration_commit: str = "192c251"
    algorithm_version: str = "perf-decision/v1"
    workload_id: str = "perf-decode-v1"
    prompt_manifest_sha256: str = "0a40e13543a1e9a3fb4d94f15f62d56a6e73086be6936433899858700dddc77c"
    prefill_workload_id: str = "perf-prefill-v1"
    prefill_manifest_sha256: str = "1bf95dab70880239a95c873430d264b3c8f17b847b383e5f451bc2d0e8d1a754"
    prefill_num_predict: int = 40
    model: str = "ledger-judge-qwen3-4b-8k"
    model_digest: str = "814d45e79cc776294ae4fafa9a7acd47cbe3e614d20b80ee83e4096fdf9e1782"
    ollama_version: str = "0.40.16"
    ollama_client_version: str = "0.40.16"
    num_ctx: int = 8192
    seed: int = 1
    temperature: float = 0.0
    num_predict: int = 400
    num_gpu: int = -1
    keep_alive: str = "10m"
    stream: bool = True
    raw: bool = False
    concurrency: int = 1
    gpu_name: str = "NVIDIA GeForce RTX 4050 Laptop GPU"
    driver_version: str = "595.99.02"
    gpu_memory_mib: int = 6141
    # Amendment 5 4.5 rule 3 (O5): the enforced limit must equal this default limit, 60.00 W.
    power_default_limit_w: float = 60.0
    power_max_limit_w: float = 75.0
    # Windows shape only (prereg:316); None on Linux, where the fields below replace it.
    power_scheme_guid: str | None = None
    kernel_release: str | None = "7.0.0-43-generic"
    ac_supply: str | None = "ACAD"
    power_profile: str | None = "balanced"
    platform_profile: str | None = "balanced-performance"
    nvidia_powerd_state: str | None = "inactive"
    # (model name, full digest) pairs from /api/tags and the hash of the server's logged settings.
    model_store_pins: tuple[tuple[str, str], ...] | None = None
    server_settings_sha256: str | None = None
    # Section 9 item 19 (Run 9 5B): hash of /usr/local/bin/ollama, llama-server and the backend
    # directory (perf_linux_setup.executable_pins_record), read at capture-pins.
    executable_pins_sha256: str | None = None
    model_export_sha256: str | None = None
    client_config_sha256: str | None = None
    power_settings_sha256: str | None = None
    performance_mode: str | None = None
    process_allowlist: tuple[str, ...] = ()
    # A reference to verified coverage or an explicitly approved qualification,
    # not a claim that current Windows counters can detect foreign CUDA work.
    cuda_guard_reference: str | None = None
    binding_reference: str | None = None
    expected_residency: Residency | None = None
    loaded_memory_interval: MemoryInterval | None = None
    baseline_decode_tps: float | None = None
    guards: GuardParameters = field(default_factory=GuardParameters)

    def __post_init__(self) -> None:
        optional = {"performance_mode", "cuda_guard_reference", "binding_reference"}
        digests = {"prompt_manifest_sha256", "prefill_manifest_sha256", "model_digest"}
        optional_digests = {
            "model_export_sha256",
            "client_config_sha256",
            "power_settings_sha256",
            "server_settings_sha256",
            "executable_pins_sha256",
        }
        capture_pins = {"model_store_pins", "server_settings_sha256", "executable_pins_sha256"}
        platform_text = (WINDOWS_FIELDS | LINUX_FIELDS) - capture_pins
        for f in fields(self):
            value = getattr(self, f.name)
            if f.name in optional | optional_digests | platform_text and value is None:
                continue
            if f.name in digests | optional_digests:
                _digest(value, f.name)
            elif isinstance(f.default, str) or f.name in optional | platform_text:
                _text(value, f.name)
        if self.power_scheme_guid is None:
            # Linux shape: every Amendment 5 identity field is present; the three capture-pins
            # fields may still be None.
            for name in sorted(platform_text - WINDOWS_FIELDS):
                if getattr(self, name) is None:
                    raise ValueError(f"{name} is required without power_scheme_guid")
        else:
            for name in sorted(LINUX_FIELDS):
                if getattr(self, name) is not None:
                    raise ValueError(f"{name} cannot be combined with power_scheme_guid")
            if isinstance(self.guards, GuardParameters) and self.guards.preload_settle_s != 0:
                raise ValueError("a power_scheme_guid contract has no pre-load settle span")
        if self.model_store_pins is not None:
            pins = self.model_store_pins
            if not isinstance(pins, (tuple, list)) or not pins:
                raise ValueError("model_store_pins must contain (model, digest) pairs")
            checked = []
            for pair in pins:
                if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                    raise ValueError("model_store_pins must contain (model, digest) pairs")
                _text(pair[0], "model store name")
                _digest(pair[1], "model store digest")
                checked.append((pair[0], pair[1]))
            if len({name for name, _ in checked}) != len(checked):
                raise ValueError("model_store_pins names a model twice")
            object.__setattr__(self, "model_store_pins", tuple(sorted(checked)))
        if re.fullmatch(r"[0-9a-f]{7,40}", self.registration_commit) is None:
            raise ValueError("registration_commit must identify committed text")
        for name in ("num_ctx", "num_predict", "prefill_num_predict", "concurrency", "gpu_memory_mib"):
            _integer(getattr(self, name), name, 1)
        _integer(self.seed, "seed")
        _integer(self.num_gpu, "num_gpu", -1)
        for name in ("temperature", "power_default_limit_w", "power_max_limit_w"):
            object.__setattr__(self, name, _number(getattr(self, name), name))
        if type(self.stream) is not bool or type(self.raw) is not bool:
            raise ValueError("stream and raw must be booleans")
        if not isinstance(self.guards, GuardParameters):
            raise ValueError("guards must be typed GuardParameters")
        if self.expected_residency is not None and not isinstance(self.expected_residency, Residency):
            raise ValueError("expected_residency must be typed Residency")
        if self.loaded_memory_interval is not None and not isinstance(
            self.loaded_memory_interval, MemoryInterval
        ):
            raise ValueError("loaded_memory_interval must be typed MemoryInterval")
        if self.baseline_decode_tps is not None:
            value = _number(self.baseline_decode_tps, "baseline_decode_tps")
            if value <= 0:
                raise ValueError("baseline_decode_tps must be positive")
            object.__setattr__(self, "baseline_decode_tps", value)
        if not isinstance(self.process_allowlist, (tuple, list)):
            raise ValueError("process_allowlist must contain identities")
        for name in self.process_allowlist:
            _text(name, "process identity")
        object.__setattr__(self, "process_allowlist", tuple(sorted(set(self.process_allowlist))))

    @classmethod
    def windows(cls, **changes) -> PerfContract:
        """The pre-Amendment-5 Windows registration (approved text 5892565): history, retained
        snapshots and the Windows code paths. Same payload and hash as before the Linux port."""
        values = {
            "registration_commit": "5892565",
            "model_digest": "208bdc6f1ab86bcc13f626ca68b77c3619c6ca119ec7e00680cab87f39ae4f5e",
            "ollama_version": "0.35.1",
            "ollama_client_version": "0.35.1",
            "driver_version": "595.97",
            "power_scheme_guid": "7d643745-3b0c-497d-b3cc-c8720ea1d3f9",
            "guards": WINDOWS_GUARDS,
            **dict.fromkeys(LINUX_FIELDS),
        }
        return cls(**{**values, **changes})

    @property
    def platform(self) -> str:
        """Derived from the shape, never stored: `power_scheme_guid` exists only on Windows."""
        return PLATFORM_LINUX if self.power_scheme_guid is None else PLATFORM_WINDOWS

    @property
    def bound(self) -> bool:
        values = [
            self.expected_residency,
            self.loaded_memory_interval,
            self.baseline_decode_tps,
            self.model_export_sha256,
            self.client_config_sha256,
            self.power_settings_sha256,
            self.performance_mode,
            self.cuda_guard_reference,
            self.binding_reference,
        ]
        if self.platform == PLATFORM_LINUX:  # Refusing pins read at capture-pins (Amendment 5 4.2, 4.3).
            values += [self.model_store_pins, self.server_settings_sha256, self.executable_pins_sha256]
        return all(value is not None for value in values) and bool(self.process_allowlist)

    def _payload(self) -> dict:
        """Exactly the fields of this contract's shape, so a Windows contract hashes as it always did."""
        payload = asdict(self)
        if self.platform == PLATFORM_LINUX:
            for name in WINDOWS_FIELDS:
                del payload[name]
        else:
            for name in LINUX_FIELDS:
                del payload[name]
            for name in LINUX_GUARD_FIELDS:
                del payload["guards"][name]
        return payload

    def canonical_json(self) -> str:
        return json.dumps(
            self._payload(), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )

    @property
    def sha256(self) -> str:
        return hashlib.sha256(
            ("ledger-perf-contract/v1\n" + self.canonical_json()).encode("utf-8")
        ).hexdigest()

    def to_snapshot(self) -> dict:
        """A detached snapshot payload; no database or case mutation here."""
        return {"contract": json.loads(self.canonical_json()), "contract_sha256": self.sha256}

    @classmethod
    def from_snapshot(cls, snapshot: dict) -> PerfContract:
        try:
            if set(snapshot) != {"contract", "contract_sha256"}:
                raise ValueError("unknown snapshot fields")
            payload = dict(snapshot["contract"])
            names = {f.name for f in fields(cls)}
            guard_names = {f.name for f in fields(GuardParameters)}
            guards = dict(payload["guards"])
            if set(payload) == names - LINUX_FIELDS and set(guards) == guard_names - LINUX_GUARD_FIELDS:
                # The Windows shape, as written before Amendment 5; a null GUID is not that shape.
                if payload["power_scheme_guid"] is None:
                    raise ValueError("power_scheme_guid missing")
                payload.update(dict.fromkeys(LINUX_FIELDS))
                guards["preload_settle_s"] = 0.0
            elif set(payload) == names - WINDOWS_FIELDS and set(guards) == guard_names:
                payload["power_scheme_guid"] = None
                pins = payload["model_store_pins"]
                if pins is not None:
                    payload["model_store_pins"] = tuple(tuple(pair) for pair in pins)
            else:
                raise ValueError("unknown or missing contract fields")
            payload["guards"] = GuardParameters(**guards)
            for name, kind in (("expected_residency", Residency), ("loaded_memory_interval", MemoryInterval)):
                if payload[name] is not None:
                    payload[name] = kind(**payload[name])
            contract = cls(**payload)
        except (TypeError, KeyError, ValueError) as exc:
            raise ValueError("invalid contract snapshot or hash binding") from exc
        if contract.sha256 != snapshot["contract_sha256"]:
            raise ValueError("contract hash mismatch")
        return contract


def registered_platform() -> str:
    """The platform of the registered defaults (Linux since Amendment 5). Owner commands that have no
    contract file yet (smokes, capture-pins, l8-contract) branch on this, one place to override."""
    return PerfContract().platform
