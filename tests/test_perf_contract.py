"""CORRECTNESS ONLY: synthetic contracts, never L8/L9/L10 measurements or bindings."""

import copy
from dataclasses import FrozenInstanceError, replace

import pytest

from ledger.perf_contract import GuardParameters, MemoryInterval, PerfContract, Residency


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


def test_amendment_4_floor_changes_identity_without_rewriting_old_snapshots():
    proposed = PerfContract()
    assert proposed.guards.preload_memory_min_mib == 100
    assert proposed.guards.preload_memory_max_mib == 900
    previous = replace(proposed, guards=replace(proposed.guards, preload_memory_min_mib=400))
    assert previous.sha256 != proposed.sha256
    restored = PerfContract.from_snapshot(previous.to_snapshot())
    assert restored == previous
    assert restored.guards.preload_memory_min_mib == 400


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
        {"power_scheme_guid": "synthetic-other-scheme"},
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
    ],
)
def test_every_contract_component_is_pinned(change):
    original = PerfContract()
    assert replace(original, **change).sha256 != original.sha256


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
