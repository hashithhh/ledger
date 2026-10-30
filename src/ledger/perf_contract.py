"""Immutable performance contract identity; no I/O or baseline inferred from fixtures.

Defaults: approved docs/results/perf-gate-preregistration.md sections 3--5,
approved text 5892565, approval record 852e000, except the PROPOSED Amendment 4
pre-load floor (docs/results/perf-gate-amendment-4.md). Values obtained later from L8
remain None. Snapshot persistence/integration belongs to Gate 3.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass, field, fields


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
    """Registered bounds, copied from pre-registration section 4, not fixtures."""

    min_ram_gib: float = 3.0
    max_start_temperature_c: float = 40.0
    max_temperature_c: float = 70.0
    preload_memory_min_mib: int = 100
    preload_memory_max_mib: int = 900
    memory_clock_mhz: int = 8201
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

    def __post_init__(self) -> None:
        for f in fields(self):
            value = getattr(self, f.name)
            if type(f.default) is int:
                _integer(value, f.name, 1)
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


@dataclass(frozen=True, slots=True)
class PerfContract:
    """A hashable contract, including both arms, provenance and eventual L8 bindings.

    Construction/hashability does not assert approval or observability. Replay
    refuses an unbound contract. A changed pin produces a different identity;
    future case snapshots must retain the complete payload plus this digest.
    """

    registration_commit: str = "5892565"
    algorithm_version: str = "perf-decision/v1"
    workload_id: str = "perf-decode-v1"
    prompt_manifest_sha256: str = "0a40e13543a1e9a3fb4d94f15f62d56a6e73086be6936433899858700dddc77c"
    prefill_workload_id: str = "perf-prefill-v1"
    prefill_manifest_sha256: str = "1bf95dab70880239a95c873430d264b3c8f17b847b383e5f451bc2d0e8d1a754"
    prefill_num_predict: int = 40
    model: str = "ledger-judge-qwen3-4b-8k"
    model_digest: str = "208bdc6f1ab86bcc13f626ca68b77c3619c6ca119ec7e00680cab87f39ae4f5e"
    ollama_version: str = "0.35.1"
    ollama_client_version: str = "0.35.1"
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
    driver_version: str = "595.97"
    gpu_memory_mib: int = 6141
    power_default_limit_w: float = 60.0
    power_max_limit_w: float = 75.0
    power_scheme_guid: str = "7d643745-3b0c-497d-b3cc-c8720ea1d3f9"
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
        optional_digests = {"model_export_sha256", "client_config_sha256", "power_settings_sha256"}
        for f in fields(self):
            value = getattr(self, f.name)
            if f.name in optional | optional_digests and value is None:
                continue
            if f.name in digests | optional_digests:
                _digest(value, f.name)
            elif isinstance(f.default, str) or f.name in optional:
                _text(value, f.name)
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

    @property
    def bound(self) -> bool:
        return all(
            value is not None
            for value in (
                self.expected_residency,
                self.loaded_memory_interval,
                self.baseline_decode_tps,
                self.model_export_sha256,
                self.client_config_sha256,
                self.power_settings_sha256,
                self.performance_mode,
                self.cuda_guard_reference,
                self.binding_reference,
            )
        ) and bool(self.process_allowlist)

    def canonical_json(self) -> str:
        return json.dumps(
            asdict(self), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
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
            if set(payload) != {f.name for f in fields(cls)}:
                raise ValueError("unknown or missing contract fields")
            payload["guards"] = GuardParameters(**payload["guards"])
            for name, kind in (("expected_residency", Residency), ("loaded_memory_interval", MemoryInterval)):
                if payload[name] is not None:
                    payload[name] = kind(**payload[name])
            contract = cls(**payload)
        except (TypeError, KeyError, ValueError) as exc:
            raise ValueError("invalid contract snapshot or hash binding") from exc
        if contract.sha256 != snapshot["contract_sha256"]:
            raise ValueError("contract hash mismatch")
        return contract
