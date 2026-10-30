"""Gate 4 shared preflight; invented samples, CORRECTNESS ONLY. Bounds come only from the contract."""

from dataclasses import replace

import pytest

from ledger.perf_contract import GuardParameters, PerfContract
from ledger.perf_gate import GpuSample, HostSample
from ledger.perf_preflight import (
    APP_CHECKLIST,
    Checklist,
    client_config_sha256,
    confirm_checklist,
    format_failures,
    parse_hardware,
    preflight_conditions,
    preflight_preload,
)

CONTRACT = PerfContract(performance_mode="SYNTHETIC-MODE")
OK = Checklist(True, "SYNTHETIC-MODE", True, ())


def host(**changes):
    values = {
        "ac_online": True,
        "power_scheme_guid": CONTRACT.power_scheme_guid,
        "free_ram_gib": 4.0,
    } | changes
    return HostSample(
        1.0, values["ac_online"], values["power_scheme_guid"], "c" * 64, values["free_ram_gib"], (), (), True
    )


def gpu(temperature=34, memory=630):
    return GpuSample(1.0, "P8", 210, 405, temperature, 1, 1, memory)


def codes(failures):
    return [f.code for f in failures]


def test_registered_bounds_pass_at_equality():
    assert preflight_conditions(CONTRACT, host(free_ram_gib=3.0), gpu(temperature=40), OK) == []
    assert preflight_preload(CONTRACT, gpu(memory=100), True) == []
    assert preflight_preload(CONTRACT, gpu(memory=900), True) == []


@pytest.mark.parametrize(
    "sample_host,sample_gpu,code,text",
    [
        (host(free_ram_gib=2.99), gpu(), "ram_below_floor", "2.99 GiB is below the registered 3 GiB"),
        (host(free_ram_gib=None), gpu(), "ram_below_floor", "unreadable"),
        (host(ac_online=False), gpu(), "ac_offline", "not on AC power"),
        (host(ac_online=None), gpu(), "ac_offline", "not on AC power"),
        (
            host(power_scheme_guid="SYNTHETIC-other"),
            gpu(),
            "power_scheme_changed",
            CONTRACT.power_scheme_guid,
        ),
        (host(), gpu(temperature=41), "gpu_start_temperature_high", "41 C exceeds the registered 40 C"),
        (None, gpu(), "host_unavailable", "no host sample"),
        (host(), None, "gpu_unavailable", "no GPU sample"),
    ],
)
def test_each_condition_failure_is_named_and_explained(sample_host, sample_gpu, code, text):
    failures = preflight_conditions(CONTRACT, sample_host, sample_gpu, OK)
    assert codes(failures) == [code] and text in failures[0].message
    assert format_failures(failures).startswith(f"PREFLIGHT FAILED (exit 2) [{code}]")


@pytest.mark.parametrize("memory", [0, 99, 901, None])
def test_preload_vram_outside_the_registered_envelope_fails(memory):
    failures = preflight_preload(CONTRACT, gpu(memory=memory), True)
    assert codes(failures) == ["preload_vram_invalid"] and "100-900 MiB" in failures[0].message


@pytest.mark.parametrize("memory", [156, 209, 249, 275, 400])
def test_amendment_4_admits_closed_app_idle_samples(memory):
    assert preflight_preload(CONTRACT, gpu(memory=memory), True) == []


def test_old_preload_bounds_remain_effective_when_explicitly_pinned():
    previous = replace(CONTRACT, guards=replace(CONTRACT.guards, preload_memory_min_mib=400))
    failures = preflight_preload(previous, gpu(memory=156), True)
    assert codes(failures) == ["preload_vram_invalid"]
    assert "400-900 MiB" in failures[0].message


def test_model_still_loaded_and_unconfirmed_checklist_fail():
    assert codes(preflight_preload(CONTRACT, gpu(), False)) == ["model_not_unloaded"]
    unconfirmed = Checklist(False, "SYNTHETIC-MODE", True, ())
    assert codes(preflight_conditions(CONTRACT, host(), gpu(), unconfirmed)) == ["checklist_unconfirmed"]


def test_bounds_are_read_from_the_contract_not_hard_coded():
    stricter = replace(
        CONTRACT, guards=replace(GuardParameters(), min_ram_gib=5.0, max_start_temperature_c=30.0)
    )
    failures = preflight_conditions(stricter, host(free_ram_gib=4.0), gpu(temperature=34), OK)
    assert codes(failures) == ["ram_below_floor", "gpu_start_temperature_high"]


def test_checklist_needs_a_typed_yes_for_every_item_and_a_reboot_answer():
    answers = iter(["yes"] * len(APP_CHECKLIST) + ["Balanced", "no"])
    checklist = confirm_checklist(lambda _: next(answers), ask_reboot=True)
    assert checklist.confirmed and checklist.performance_mode == "Balanced" and checklist.rebooted is False
    answers = iter(["yes", "y"] + ["yes"] * (len(APP_CHECKLIST) - 2) + ["Balanced", "no"])
    assert not confirm_checklist(lambda _: next(answers), ask_reboot=True).confirmed
    answers = iter(["yes"] * len(APP_CHECKLIST) + ["Balanced", "maybe"])
    assert not confirm_checklist(lambda _: next(answers), ask_reboot=True).confirmed


def test_hardware_row_is_parsed_or_left_unreadable():
    row = "NVIDIA GeForce RTX 4050 Laptop GPU, 595.97, 6141 MiB, 60.00 W, 75.00 W\n"
    parsed = parse_hardware(row, "SYNTHETIC-MODE")
    assert (parsed.gpu_name, parsed.driver_version, parsed.gpu_memory_mib) == (
        CONTRACT.gpu_name,
        CONTRACT.driver_version,
        CONTRACT.gpu_memory_mib,
    )
    assert (parsed.power_default_limit_w, parsed.power_max_limit_w) == (60.0, 75.0)
    broken = parse_hardware("NVIDIA GeForce RTX 4050 Laptop GPU, 595.97, [N/A], 60.00 W, 75.00 W", None)
    assert broken.gpu_memory_mib is None  # The core then reports hardware_changed; nothing is assumed.


def test_client_config_hash_tracks_the_effective_request_configuration():
    assert client_config_sha256(CONTRACT) == client_config_sha256(PerfContract(performance_mode="other"))
    assert client_config_sha256(CONTRACT) != client_config_sha256(replace(CONTRACT, num_gpu=24))
