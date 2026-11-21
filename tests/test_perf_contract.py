"""CORRECTNESS ONLY: synthetic contracts, never L8/L9/L10 measurements or bindings."""

import copy
import json
from dataclasses import FrozenInstanceError, fields, replace

import pytest

from ledger.perf_contract import (
    LINUX_FIELDS,
    WINDOWS_GUARDS,
    GuardParameters,
    MemoryInterval,
    PerfContract,
    Residency,
)

# Identity of the registered defaults before and after Amendment 5 (192c251).
WINDOWS_DEFAULT_SHA256 = "673532bc82c3918776f76a5e95907771173f762020527c44fcce7c8ac7bcfe95"
LINUX_DEFAULT_SHA256 = "b35ad12f04126e9792579a8d1ca9bb05e3ef6c0178d4af1b29a33f7220b049e3"
# The default contract payload exactly as `perf_contract.py` at 192c251 serialised it.
WINDOWS_DEFAULT_PAYLOAD = json.loads(
    '{"algorithm_version":"perf-decision/v1","baseline_decode_tps":null,"binding_reference":null,'
    '"client_config_sha256":null,"concurrency":1,"cuda_guard_reference":null,"driver_version":"595.97",'
    '"expected_residency":null,"gpu_memory_mib":6141,"gpu_name":"NVIDIA GeForce RTX 4050 Laptop GPU",'
    '"guards":{"busy_consecutive_samples":2,"busy_threshold_pct":5.0,"clock_edge_exclusion_s":1.0,'
    '"delayed_gpu_gap_s":1.0,"gpu_period_s":0.25,"host_period_s":1.0,"idle_check_s":10.0,'
    '"idle_settle_s":2.0,"max_delayed_gpu_fraction":0.01,"max_gpu_gap_s":2.0,"max_host_gap_s":3.0,'
    '"max_start_temperature_c":40.0,"max_temperature_c":70.0,"memory_clock_mhz":8201,"min_ram_gib":3.0,'
    '"preload_memory_max_mib":900,"preload_memory_min_mib":400,"request_timeout_s":120.0,'
    '"scored_min_s_exclusive":45.0,"warmup_cv_max_pct":1.0,"warmup_max_requests":30,"warmup_max_s":300.0,'
    '"warmup_mean_drift_max_pct":1.0,"warmup_min_requests":6,"warmup_min_s":90.0,'
    '"warmup_temperature_drift_max_c":2.0,"warmup_window_requests":3},"keep_alive":"10m",'
    '"loaded_memory_interval":null,"model":"ledger-judge-qwen3-4b-8k",'
    '"model_digest":"208bdc6f1ab86bcc13f626ca68b77c3619c6ca119ec7e00680cab87f39ae4f5e",'
    '"model_export_sha256":null,"num_ctx":8192,"num_gpu":-1,"num_predict":400,'
    '"ollama_client_version":"0.35.1","ollama_version":"0.35.1","performance_mode":null,'
    '"power_default_limit_w":60.0,"power_max_limit_w":75.0,'
    '"power_scheme_guid":"7d643745-3b0c-497d-b3cc-c8720ea1d3f9","power_settings_sha256":null,'
    '"prefill_manifest_sha256":"1bf95dab70880239a95c873430d264b3c8f17b847b383e5f451bc2d0e8d1a754",'
    '"prefill_num_predict":40,"prefill_workload_id":"perf-prefill-v1","process_allowlist":[],'
    '"prompt_manifest_sha256":"0a40e13543a1e9a3fb4d94f15f62d56a6e73086be6936433899858700dddc77c",'
    '"raw":false,"registration_commit":"5892565","seed":1,"stream":true,"temperature":0.0,'
    '"workload_id":"perf-decode-v1"}'
)
STORE_PINS = (("synthetic-a:latest", "a" * 64), ("synthetic-b:latest", "b" * 64))


def test_registered_defaults_do_not_invent_l8_bindings():
    contract = PerfContract()
    assert contract.workload_id == "perf-decode-v1"
    assert contract.prompt_manifest_sha256 == (
        "0a40e13543a1e9a3fb4d94f15f62d56a6e73086be6936433899858700dddc77c"
    )
    assert contract.prefill_workload_id == "perf-prefill-v1"
    assert contract.prefill_manifest_sha256 == (
        "1bf95dab70880239a95c873430d264b3c8f17b847b383e5f451bc2d0e8d1a754"
    )
    assert (contract.num_ctx, contract.seed, contract.temperature, contract.num_predict) == (8192, 1, 0, 400)
    assert contract.prefill_num_predict == 40
    assert contract.expected_residency is None
    assert contract.loaded_memory_interval is None
    assert contract.baseline_decode_tps is None
    assert not contract.bound


def test_hash_and_snapshot_roundtrip_are_stable():
    contract = PerfContract()
    assert len(contract.sha256) == 64
    assert contract.sha256 == PerfContract().sha256
    assert hash(contract) == hash(PerfContract())
    assert PerfContract.from_snapshot(contract.to_snapshot()) == contract


@pytest.mark.parametrize(
    "change",
    [
        {"registration_commit": "abcdef0"},
        {"algorithm_version": "synthetic-other-algorithm"},
        {"workload_id": "synthetic-other-workload"},
        {"prompt_manifest_sha256": "a" * 64},
        {"prefill_workload_id": "synthetic-other-prefill"},
        {"prefill_manifest_sha256": "b" * 64},
        {"prefill_num_predict": 41},
        {"model": "synthetic-other-model"},
        {"model_digest": "c" * 64},
        {"ollama_version": "synthetic-other-version"},
        {"ollama_client_version": "synthetic-other-client"},
        {"num_ctx": 4096},
        {"seed": 2},
        {"temperature": 0.1},
        {"num_predict": 399},
        {"num_gpu": 24},
        {"keep_alive": "9m"},
        {"stream": False},
        {"raw": True},
        {"concurrency": 2},
        {"gpu_name": "synthetic-other-card"},
        {"driver_version": "synthetic-other-driver"},
        {"gpu_memory_mib": 6000},
        {"power_default_limit_w": 61},
        {"power_max_limit_w": 74},
        {"kernel_release": "synthetic-other-kernel"},
        {"ac_supply": "synthetic-other-supply"},
        {"power_profile": "synthetic-other-profile"},
        {"platform_profile": "synthetic-other-platform-profile"},
        {"nvidia_powerd_state": "active"},
        {"model_store_pins": STORE_PINS},
        {"server_settings_sha256": "9" * 64},
        {"model_export_sha256": "d" * 64},
        {"client_config_sha256": "e" * 64},
        {"power_settings_sha256": "f" * 64},
        {"performance_mode": "synthetic-mode"},
        {"process_allowlist": ("synthetic-desktop",)},
        {"cuda_guard_reference": "synthetic-qualification"},
        {"expected_residency": Residency("synthetic-GPU", "synthetic-size")},
        {"loaded_memory_interval": MemoryInterval(1000, 1100)},
        {"baseline_decode_tps": 100.0},
        {"binding_reference": "synthetic-owner-promotion"},
        {"guards": replace(GuardParameters(), memory_clock_mhz=8100)},
        {"guards": replace(GuardParameters(), preload_memory_max_mib=65)},
        {"guards": replace(GuardParameters(), preload_memory_min_mib=1)},
        {"guards": replace(GuardParameters(), preload_settle_s=1.75)},
    ],
)
def test_every_contract_component_is_pinned(change):
    original = PerfContract()
    assert replace(original, **change).sha256 != original.sha256


def test_registered_defaults_are_amendment_5_line_by_line():
    """docs/results/perf-gate-amendment-5-linux.md: 4.1-4.5, 4.10, 4.11, section 6, section 9 items 2/3/20."""
    contract = PerfContract()
    assert contract.platform == "linux"
    assert contract.registration_commit == "192c251"  # Section 6: the amendment's approval commit.
    assert contract.ollama_version == contract.ollama_client_version == "0.40.16"  # 4.2
    assert contract.model_digest == "814d45e79cc776294ae4fafa9a7acd47cbe3e614d20b80ee83e4096fdf9e1782"  # 4.3
    assert contract.driver_version == "595.99.02"  # 4.4
    assert contract.kernel_release == "7.0.0-43-generic"  # 4.1
    assert (contract.ac_supply, contract.power_profile, contract.platform_profile) == (
        "ACAD",
        "balanced",
        "balanced-performance",
    )  # 4.5 rules 1-2
    assert contract.nvidia_powerd_state == "inactive"  # 4.5 "stopped for every session"
    assert contract.power_scheme_guid is None  # Replaced by the power identity fields above.
    assert (contract.power_default_limit_w, contract.power_max_limit_w) == (60.0, 75.0)  # 4.4; 4.5 rule 3
    # Read at capture-pins; nothing is invented here (4.2, 4.3).
    assert contract.model_store_pins is None and contract.server_settings_sha256 is None
    guards = contract.guards
    assert (guards.preload_memory_min_mib, guards.preload_memory_max_mib) == (0, 64)  # 4.10
    assert guards.preload_settle_s == 2.0  # 4.10 settle rule (O2)
    assert guards.memory_clock_mhz == 8001  # 4.11
    # Carried unchanged (section 5).
    assert (guards.min_ram_gib, guards.max_start_temperature_c, guards.max_temperature_c) == (3.0, 40.0, 70.0)
    assert (guards.request_timeout_s, guards.warmup_min_s, guards.idle_settle_s) == (120.0, 90.0, 2.0)
    assert contract.gpu_name == "NVIDIA GeForce RTX 4050 Laptop GPU" and contract.gpu_memory_mib == 6141


def test_the_judge_digest_is_the_one_the_owner_probe_recorded():
    from pathlib import Path

    evidence = Path(__file__).parent / "fixtures" / "perf" / "linux-20261111"
    for arm in ("loaded-20261111T210500", "loaded-20261111T212811"):
        tags = json.loads((evidence / arm / "api-tags.json").read_text(encoding="utf-8"))
        digests = {m["name"]: m["digest"] for m in tags["models"]}
        assert digests[PerfContract().model + ":latest"] == PerfContract().model_digest
        version = json.loads((evidence / arm / "api-version.json").read_text(encoding="utf-8"))
        assert version == {"version": PerfContract().ollama_version}


def test_contract_identity_before_and_after_amendment_5():
    assert PerfContract.windows().sha256 == WINDOWS_DEFAULT_SHA256
    assert PerfContract().sha256 == LINUX_DEFAULT_SHA256
    assert PerfContract.windows().platform == "windows" and PerfContract.windows().guards == WINDOWS_GUARDS


def test_a_snapshot_written_before_amendment_5_loads_unchanged():
    snapshot = {"contract": copy.deepcopy(WINDOWS_DEFAULT_PAYLOAD), "contract_sha256": WINDOWS_DEFAULT_SHA256}
    contract = PerfContract.from_snapshot(snapshot)
    assert contract == PerfContract.windows() and contract.sha256 == WINDOWS_DEFAULT_SHA256
    assert contract.to_snapshot() == snapshot  # Same payload: no Linux field, no settle span.
    assert contract.power_scheme_guid == "7d643745-3b0c-497d-b3cc-c8720ea1d3f9"
    assert (contract.guards.preload_memory_min_mib, contract.guards.preload_memory_max_mib) == (400, 900)
    assert contract.guards.memory_clock_mhz == 8201 and contract.guards.preload_settle_s == 0
    assert all(getattr(contract, name) is None for name in LINUX_FIELDS)


def test_a_bound_windows_snapshot_keeps_its_hash():
    bound = PerfContract.windows(
        expected_residency=Residency("SYNTHETIC-GPU", "SYNTHETIC-SIZE"),
        loaded_memory_interval=MemoryInterval(900, 1100),
        baseline_decode_tps=100,
        process_allowlist=("synthetic-server",),
    )
    snapshot = bound.to_snapshot()
    assert set(snapshot["contract"]) == set(WINDOWS_DEFAULT_PAYLOAD)
    assert set(snapshot["contract"]["guards"]) == set(WINDOWS_DEFAULT_PAYLOAD["guards"])
    assert PerfContract.from_snapshot(snapshot) == bound


def test_the_two_snapshot_shapes_never_mix():
    linux = PerfContract().to_snapshot()
    assert "power_scheme_guid" not in linux["contract"] and LINUX_FIELDS <= set(linux["contract"])
    assert not LINUX_FIELDS & set(WINDOWS_DEFAULT_PAYLOAD)
    with pytest.raises(ValueError):  # A Linux field next to the scheme GUID.
        PerfContract.windows(kernel_release="7.0.0-43-generic")
    with pytest.raises(ValueError):  # The Linux shape needs every identity field.
        replace(PerfContract(), nvidia_powerd_state=None)
    with pytest.raises(ValueError):
        replace(PerfContract(), power_scheme_guid="7d643745-3b0c-497d-b3cc-c8720ea1d3f9")
    with pytest.raises(ValueError):  # The Windows shape cannot express a settle span.
        PerfContract.windows(guards=GuardParameters())
    for mutate in (
        lambda c: c.update(kernel_release="7.0.0-43-generic"),
        lambda c: c.update(power_scheme_guid=None),
        lambda c: c["guards"].update(preload_settle_s=0.0),
        lambda c: c.pop("power_scheme_guid"),
    ):
        payload = copy.deepcopy(WINDOWS_DEFAULT_PAYLOAD)
        mutate(payload)
        forged = PerfContract.windows().to_snapshot() | {"contract": payload}
        with pytest.raises(ValueError):
            PerfContract.from_snapshot(forged)
    for mutate in (
        lambda c: c.update(power_scheme_guid="7d643745-3b0c-497d-b3cc-c8720ea1d3f9"),
        lambda c: c.pop("nvidia_powerd_state"),
        lambda c: c["guards"].pop("preload_settle_s"),
    ):
        payload = copy.deepcopy(linux["contract"])
        mutate(payload)
        with pytest.raises(ValueError):
            PerfContract.from_snapshot(linux | {"contract": payload})


def test_only_the_preload_minimum_may_be_zero():
    """Amendment 5 section 9 item 3: 0 means "no lower bound" for this one field."""
    assert GuardParameters(preload_memory_min_mib=0).preload_memory_min_mib == 0
    for f in fields(GuardParameters):
        if type(f.default) is int and f.name != "preload_memory_min_mib":
            with pytest.raises(ValueError):
                GuardParameters(**{f.name: 0})
    for bad in (-1, True, 0.0, "0"):
        with pytest.raises(ValueError):
            GuardParameters(preload_memory_min_mib=bad)
    with pytest.raises(ValueError):
        GuardParameters(preload_memory_min_mib=65)  # Above the 64 MiB maximum: reversed interval.


def test_capture_pins_fields_are_validated_and_required_for_a_bound_linux_contract():
    values = {
        "expected_residency": Residency("synthetic-GPU", "synthetic-size"),
        "loaded_memory_interval": MemoryInterval(1000, 1100),
        "baseline_decode_tps": 100.0,
        "model_export_sha256": "a" * 64,
        "client_config_sha256": "b" * 64,
        "power_settings_sha256": "c" * 64,
        "performance_mode": "synthetic-mode",
        "process_allowlist": ("synthetic-desktop",),
        "cuda_guard_reference": "synthetic-qualification",
        "binding_reference": "synthetic-owner-promotion",
    }
    assert PerfContract.windows(**values).bound
    assert not PerfContract(**values).bound
    assert not PerfContract(**values, model_store_pins=STORE_PINS).bound
    assert not PerfContract(**values, server_settings_sha256="d" * 64).bound
    pins = {"server_settings_sha256": "d" * 64, "executable_pins_sha256": "e" * 64}
    assert not PerfContract(**values, model_store_pins=STORE_PINS, server_settings_sha256="d" * 64).bound
    assert not PerfContract(**values, model_store_pins=STORE_PINS, executable_pins_sha256="e" * 64).bound
    bound = PerfContract(**values, model_store_pins=list(reversed(STORE_PINS)), **pins)
    assert bound.bound and bound.model_store_pins == STORE_PINS  # Sorted: one canonical identity.
    assert PerfContract.from_snapshot(bound.to_snapshot()) == bound
    for bad in (
        (),
        "synthetic-a:latest",
        (("synthetic-a:latest", "A" * 64),),
        (("synthetic-a:latest", "a" * 63),),
        (("", "a" * 64),),
        (("synthetic-a:latest", "a" * 64), ("synthetic-a:latest", "b" * 64)),
        (("synthetic-a:latest", "a" * 64, "extra"),),
    ):
        with pytest.raises(ValueError):
            PerfContract(model_store_pins=bad)
    for bad in ("x" * 64, "A" * 64, ""):
        with pytest.raises(ValueError):
            PerfContract(server_settings_sha256=bad)


def test_allowlist_is_an_immutable_set_of_identities():
    names = ["synthetic-b", "synthetic-a"]
    contract = PerfContract(process_allowlist=names)
    names.append("synthetic-c")
    assert contract.process_allowlist == ("synthetic-a", "synthetic-b")
    assert contract.sha256 == PerfContract(process_allowlist=("synthetic-b", "synthetic-a")).sha256
    with pytest.raises(FrozenInstanceError):
        contract.num_ctx = 2


def test_snapshot_mutation_cannot_mutate_or_silently_reidentify_contract():
    contract = PerfContract()
    snap = contract.to_snapshot()
    snap["contract"]["guards"]["max_gpu_gap_s"] = 99
    assert contract.guards.max_gpu_gap_s == 2
    with pytest.raises(ValueError, match="hash"):
        PerfContract.from_snapshot(snap)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1, True, "100"])
def test_invalid_baseline_cannot_be_frozen(bad):
    with pytest.raises((ValueError, TypeError)):
        PerfContract(baseline_decode_tps=bad)


@pytest.mark.parametrize("field", ["num_ctx", "seed", "num_predict", "prefill_num_predict", "num_gpu"])
def test_integer_pins_do_not_coerce_booleans_or_text(field):
    with pytest.raises((ValueError, TypeError)):
        PerfContract(**{field: True})
    with pytest.raises((ValueError, TypeError)):
        PerfContract(**{field: "1"})


@pytest.mark.parametrize("bad", ["", "x" * 64, "a" * 63, "A" * 64, None])
def test_required_digest_is_strict(bad):
    with pytest.raises((ValueError, TypeError)):
        PerfContract(model_digest=bad)


@pytest.mark.parametrize("interval", [(2, 1), (-1, 1), (True, 1), (1.5, 2)])
def test_invalid_memory_interval_is_rejected(interval):
    with pytest.raises((ValueError, TypeError)):
        MemoryInterval(*interval)


@pytest.mark.parametrize("field", ["processor_split", "model_size"])
@pytest.mark.parametrize("bad", ["", "N/A", "[N/A]", None, True, "bad\x00field"])
def test_expected_residency_must_be_readable(field, bad):
    values = {"processor_split": "synthetic-GPU", "model_size": "synthetic-size", field: bad}
    with pytest.raises((ValueError, TypeError)):
        Residency(**values)


def test_unknown_snapshot_fields_and_forged_hash_are_rejected():
    snap = PerfContract().to_snapshot()
    extra = copy.deepcopy(snap)
    extra["contract"]["unregistered_threshold"] = 0
    with pytest.raises(ValueError):
        PerfContract.from_snapshot(extra)
    snap["contract_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="hash"):
        PerfContract.from_snapshot(snap)


def test_numeric_equivalence_has_one_canonical_identity():
    assert PerfContract(temperature=0).sha256 == PerfContract(temperature=-0.0).sha256


@pytest.mark.parametrize("value", [float("nan"), float("inf"), True, -1])
def test_guard_parameters_reject_nonfinite_or_negative_bounds(value):
    with pytest.raises(ValueError):
        GuardParameters(max_gpu_gap_s=value)
