"""CORRECTNESS ONLY: invented records/timestamps, no server, GPU, or L8/L9/L10 evidence."""

from dataclasses import replace
from itertools import product

import pytest

from ledger.perf_contract import MemoryInterval, PerfContract, Residency
from ledger.perf_gate import (
    DecodeRecord,
    EngineActivity,
    GpuSample,
    Hardware,
    HostSample,
    InvalidMeasurement,
    ResidencySample,
    RunEvidence,
    aggregate_attempt,
    assess_warmup,
    baseline_rate,
    decode_rate,
    evaluate_run,
    gap_issues,
    prefill_rate,
    sample_cv_pct,
)


@pytest.fixture
def synthetic_run():
    """Fake expected values deliberately differ from exploratory machine observations."""
    contract = PerfContract(
        expected_residency=Residency("SYNTHETIC-GPU", "SYNTHETIC-SIZE"),
        loaded_memory_interval=MemoryInterval(900, 1100),
        baseline_decode_tps=100,
        model_export_sha256="a" * 64,
        client_config_sha256="b" * 64,
        power_settings_sha256="c" * 64,
        performance_mode="SYNTHETIC-MODE",
        process_allowlist=("synthetic-ollama", "synthetic-desktop"),
        cuda_guard_reference="SYNTHETIC-qualification-only",
        binding_reference="SYNTHETIC-owner-promotion-only",
    )
    # Cold load completes at 11. Thirteen 7-second throwaways first qualify at 91 seconds.
    warmup = tuple(
        DecodeRecord(f"w{i}", 350, 3_500_000_000, 11 + i * 7, 18 + i * 7, phase="warmup") for i in range(13)
    )
    attempts = tuple(
        tuple(
            DecodeRecord(
                f"a{a + 1}-p{j + 1:02d}", 200, 2_000_000_000, 102 + (a * 12 + j) * 2, 104 + (a * 12 + j) * 2
            )
            for j in range(12)
        )
        for a in range(3)
    )
    gpu = tuple(
        GpuSample(
            t / 4,
            "P8" if t < 40 else "P0",
            210 if t < 40 else 2600,
            405 if t < 40 else 8201,
            35 if t < 40 else 50,
            1 if t < 40 else 4,
            0 if t < 40 else 90,
            512 if t < 40 else 1000,
        )
        for t in range(697)
    )
    host = tuple(
        HostSample(
            t,
            True,
            contract.power_scheme_guid,
            "c" * 64,
            4,
            ("synthetic-ollama", "synthetic-desktop"),
            (),
            True,
        )
        for t in range(175)
    )
    residency = tuple(ResidencySample(t, "SYNTHETIC-GPU", "SYNTHETIC-SIZE") for t in range(11, 175))
    evidence = RunEvidence(
        contract_sha256=contract.sha256,
        hardware=Hardware(
            contract.gpu_name, contract.driver_version, contract.gpu_memory_mib, 60, 75, "SYNTHETIC-MODE"
        ),
        monitor_start=0,
        monitor_end=174,
        load_started_at=10,
        cold_completed_at=11,
        preload_model_absent=True,
        preload_memory_mib=512,
        owner_no_competing_jobs=True,
        warmup=warmup,
        attempts=attempts,
        gpu=gpu,
        host=host,
        residency=residency,
    )
    return contract, evidence


def changed_speed(evidence, rates):
    return replace(
        evidence,
        attempts=tuple(
            tuple(replace(r, eval_count=int(rate * 2)) for r in attempt)
            for attempt, rate in zip(evidence.attempts, rates, strict=True)
        ),
    )


def changed_residency(evidence, field="processor_split", value="SYNTHETIC-CHANGED"):
    samples = list(evidence.residency)
    samples[50] = replace(samples[50], **{field: value})
    return replace(evidence, residency=tuple(samples))


def changed_loaded_memory(evidence, value=1200):
    return replace(
        evidence,
        gpu=tuple(replace(s, memory_used_mib=value) if s.timestamp >= 11 else s for s in evidence.gpu),
    )


@pytest.mark.parametrize(
    "mismatch,memory_out,guard_failure,unreadable,exit_code,reason",
    [
        (False, False, False, False, 0, "passed"),
        (True, False, False, False, 1, "residency_changed"),
        (False, True, False, False, 2, "vram_envelope_exceeded"),
        (True, True, False, False, 1, "residency_changed"),
        (False, False, True, False, 2, "ac_offline"),
        (True, False, True, False, 2, "ac_offline"),
        (False, True, True, False, 2, "ac_offline"),
        (True, True, True, False, 2, "ac_offline"),
        (False, False, False, True, 2, "residency_unreadable"),
        (True, True, False, True, 2, "residency_unreadable"),
    ],
)
def test_every_residency_memory_and_infrastructure_precedence_case(
    synthetic_run,
    mismatch,
    memory_out,
    guard_failure,
    unreadable,
    exit_code,
    reason,
):
    contract, evidence = synthetic_run
    if mismatch:
        evidence = changed_residency(evidence)
    if memory_out:
        evidence = changed_loaded_memory(evidence)
    if guard_failure:
        evidence = replace(evidence, host=(replace(evidence.host[0], ac_online=False), *evidence.host[1:]))
    if unreadable:
        evidence = changed_residency(evidence, "model_size", None)
    result = evaluate_run(contract, evidence)
    assert result.exit_code == exit_code
    assert reason in result.reasons
    if mismatch and memory_out and not guard_failure and not unreadable:
        assert "vram_envelope_exceeded" in result.signals


@pytest.mark.parametrize("passing", list(product((False, True), repeat=3)))
def test_all_eight_majority_outcomes_and_equality(synthetic_run, passing):
    contract, evidence = synthetic_run
    result = evaluate_run(contract, changed_speed(evidence, [95 if p else 94 for p in passing]))
    assert result.exit_code == (0 if sum(passing) >= 2 else 1)
    assert result.attempt_passes == passing


@pytest.mark.parametrize("field", ["processor_split", "model_size"])
def test_residency_change_is_whole_run_even_with_three_fast_attempts(synthetic_run, field):
    contract, evidence = synthetic_run
    result = evaluate_run(contract, changed_residency(evidence, field))
    assert result.exit_code == 1 and result.reasons == ("residency_changed",)
    assert result.attempt_passes == (True, True, True)


def test_memory_only_suspicion_outranks_three_slow_attempts(synthetic_run):
    contract, evidence = synthetic_run
    evidence = changed_loaded_memory(changed_speed(evidence, [50, 50, 50]))
    result = evaluate_run(contract, evidence)
    assert result.exit_code == 2 and result.reasons == ("vram_envelope_exceeded",)
    assert result.attempt_passes == (False, False, False)


@pytest.mark.parametrize("idle_memory", [99, 901, None, float("nan")])
def test_preload_failure_outranks_both_postload_changes(synthetic_run, idle_memory):
    contract, evidence = synthetic_run
    evidence = changed_loaded_memory(changed_residency(evidence))
    result = evaluate_run(contract, replace(evidence, preload_memory_mib=idle_memory))
    assert result.exit_code == 2 and "preload_vram_invalid" in result.reasons


def test_l9_uses_bound_dose_not_default_and_residency_is_not_decode_detection(synthetic_run):
    contract, evidence = synthetic_run
    dose = replace(
        contract,
        num_gpu=24,
        expected_residency=Residency("SYNTHETIC-DOSE", "SYNTHETIC-DOSE-SIZE"),
        loaded_memory_interval=MemoryInterval(700, 800),
    )
    evidence = replace(
        evidence,
        contract_sha256=dose.sha256,
        residency=tuple(
            replace(s, processor_split="SYNTHETIC-DOSE", model_size="SYNTHETIC-DOSE-SIZE")
            for s in evidence.residency
        ),
    )
    evidence = changed_loaded_memory(evidence, 750)
    result = evaluate_run(dose, evidence)
    assert result.exit_code == 0
    changed = evaluate_run(dose, changed_residency(evidence))
    assert changed.exit_code == 1 and changed.decode_regressed is False


@pytest.mark.parametrize(
    "field",
    [
        "expected_residency",
        "loaded_memory_interval",
        "baseline_decode_tps",
        "binding_reference",
        "cuda_guard_reference",
    ],
)
def test_unbound_inputs_never_silently_pass(synthetic_run, field):
    contract, evidence = synthetic_run
    unbound = replace(contract, **{field: None})
    result = evaluate_run(unbound, replace(evidence, contract_sha256=unbound.sha256))
    assert result.exit_code == 2 and "contract_unbound" in result.reasons


def test_contract_identity_mismatch_is_infrastructure_not_a_new_baseline(synthetic_run):
    contract, evidence = synthetic_run
    changed = replace(contract, model_digest="e" * 64)
    result = evaluate_run(changed, evidence)
    assert result.exit_code == 2 and "contract_mismatch" in result.reasons


@pytest.mark.parametrize(
    "bad",
    [None, 0, -1, True, "2", 1.5, float("nan"), float("inf"), pytest.param(10**5000, id="overlong-integer")],
)
@pytest.mark.parametrize("field", ["eval_count", "eval_duration_ns"])
def test_bad_metrics_never_look_like_a_regression(synthetic_run, bad, field):
    contract, evidence = synthetic_run
    first = list(evidence.attempts[0])
    first[0] = replace(first[0], **{field: bad})
    evidence = replace(evidence, attempts=(tuple(first), *evidence.attempts[1:]))
    assert evaluate_run(contract, evidence).exit_code == 2


def test_missing_terminal_record_and_wrong_phase_are_infrastructure(synthetic_run):
    contract, evidence = synthetic_run
    for changes in ({"done": False}, {"phase": "cold"}, {"prompt_id": "wrong-slot"}):
        first = (replace(evidence.attempts[0][0], **changes), *evidence.attempts[0][1:])
        assert (
            evaluate_run(contract, replace(evidence, attempts=(first, *evidence.attempts[1:]))).exit_code == 2
        )


@pytest.mark.parametrize("attempts", [(), ((), (), ()), ((None,),), None])
def test_empty_incomplete_or_malformed_suite_is_never_pass(synthetic_run, attempts):
    contract, evidence = synthetic_run
    assert evaluate_run(contract, replace(evidence, attempts=attempts)).exit_code == 2


def test_aggregate_is_duration_weighted_and_preserves_short_output():
    records = (DecodeRecord("x", 1000, 10_000_000_000, 0, 10), DecodeRecord("y", 1, 1_000_000_000, 10, 11))
    assert aggregate_attempt(records) == pytest.approx(1001 / 11)
    assert decode_rate(1, 1_000_000_000) == 1


def test_baseline_uses_thirty_attempts_not_a_pilot_value():
    assert baseline_rate(tuple(range(1, 31))) == 15.5
    for bad in ((), (1,) * 29, (1,) * 31, (float("nan"),) * 30):
        with pytest.raises(InvalidMeasurement):
            baseline_rate(bad)


def test_cv_is_sample_standard_deviation():
    assert sample_cv_pct((1, 2, 3)) == 50
    assert sample_cv_pct((2, 2, 2)) == 0


def test_prefill_subtracts_cache_but_is_report_only(synthetic_run):
    assert prefill_rate(100, 40, 1_000_000_000) == 60
    assert prefill_rate(100, 100, 1_000_000_000) is None
    for cached in (None, -1, 101, True, float("nan")):
        assert prefill_rate(100, cached, 1_000_000_000) is None


def test_warmup_first_stable_count_and_no_lucky_restart(synthetic_run):
    contract, evidence = synthetic_run
    result = assess_warmup(evidence.warmup, evidence.gpu, 11, contract.guards)
    assert result.stable and result.count == 13
    assert not assess_warmup(evidence.warmup[:12], evidence.gpu, 11, contract.guards).stable
    extra = (*evidence.warmup, replace(evidence.warmup[-1], started_at=102, ended_at=109))
    assert (
        "warmup_continued_after_stability" in assess_warmup(extra, evidence.gpu, 11, contract.guards).issues
    )


def test_warmup_noise_temperature_and_phase_are_not_hidden(synthetic_run):
    contract, evidence = synthetic_run
    noisy = tuple(replace(r, eval_count=100 if i % 2 else 350) for i, r in enumerate(evidence.warmup))
    assert not assess_warmup(noisy, evidence.gpu, 11, contract.guards).stable
    cold = (replace(evidence.warmup[0], phase="cold"), *evidence.warmup[1:])
    assert not assess_warmup(cold, evidence.gpu, 11, contract.guards).stable


@pytest.mark.parametrize(
    "field,bad,reason",
    [
        ("ac_online", None, "ac_offline"),
        ("power_scheme_guid", "changed", "power_scheme_changed"),
        ("power_settings_sha256", "d" * 64, "power_settings_changed"),
        ("free_ram_gib", 2.99, "ram_below_floor"),
        ("counters_readable", False, "competing_load_unreadable"),
        ("process_identities", ("unexpected-process",), "unexpected_gpu_process"),
    ],
)
def test_host_guards_are_enforced(synthetic_run, field, bad, reason):
    contract, evidence = synthetic_run
    samples = (replace(evidence.host[0], **{field: bad}), *evidence.host[1:])
    result = evaluate_run(contract, replace(evidence, host=samples))
    assert result.exit_code == 2 and reason in result.reasons


def test_foreign_engine_load_requires_two_consecutive_samples(synthetic_run):
    contract, evidence = synthetic_run
    samples = list(evidence.host)
    load = (EngineActivity("synthetic-desktop", "copy", 5.1),)
    samples[50] = replace(samples[50], engines=load)
    assert evaluate_run(contract, replace(evidence, host=tuple(samples))).exit_code == 0
    samples[51] = replace(samples[51], engines=load)
    result = evaluate_run(contract, replace(evidence, host=tuple(samples)))
    assert result.exit_code == 2 and "competing_gpu_load" in result.reasons


def test_idle_utilization_guard_after_settle_and_no_presence_heuristic(synthetic_run):
    contract, evidence = synthetic_run
    gpu = tuple(replace(s, utilization_pct=6) if 3 <= s.timestamp < 6 else s for s in evidence.gpu)
    result = evaluate_run(contract, replace(evidence, gpu=gpu))
    assert result.exit_code == 2 and "idle_gpu_load" in result.reasons


@pytest.mark.parametrize(
    "field,bad,reason",
    [
        ("temperature_c", 71, "gpu_temperature_high"),
        ("temperature_c", None, "gpu_telemetry_unreadable"),
        ("throttle_bits", 8, "unexpected_throttle_bits"),
        ("throttle_bits", None, "gpu_telemetry_unreadable"),
        ("memory_clock_mhz", 8001, "memory_clock_changed"),
        ("memory_used_mib", None, "gpu_telemetry_unreadable"),
    ],
)
def test_gpu_guards_are_enforced(synthetic_run, field, bad, reason):
    contract, evidence = synthetic_run
    gpu = tuple(replace(s, **{field: bad}) if 120 <= s.timestamp <= 121 else s for s in evidence.gpu)
    result = evaluate_run(contract, replace(evidence, gpu=gpu))
    assert result.exit_code == 2 and reason in result.reasons


def test_p0_idle_bit_between_requests_and_record_only_fields_do_not_fail(synthetic_run):
    contract, evidence = synthetic_run
    gpu = tuple(replace(s, power_draw_w=None) for s in evidence.gpu)
    gpu = (replace(gpu[0], pstate="P0", throttle_bits=1), *gpu[1:])
    host = tuple(replace(s, cpu_utilization_pct=100) for s in evidence.host)
    assert evaluate_run(contract, replace(evidence, gpu=gpu, host=host)).exit_code == 0


@pytest.mark.parametrize("preload_memory", [100, 900])
def test_guard_boundaries_are_inclusive(synthetic_run, preload_memory):
    contract, evidence = synthetic_run
    gpu = tuple(
        replace(
            s,
            temperature_c=40 if s.timestamp < 10 else 70,
            memory_used_mib=preload_memory if s.timestamp < 10 else 900,
        )
        for s in evidence.gpu
    )
    host = tuple(replace(s, free_ram_gib=3) for s in evidence.host)
    assert (
        evaluate_run(
            contract, replace(evidence, gpu=gpu, host=host, preload_memory_mib=preload_memory)
        ).exit_code
        == 0
    )


@pytest.mark.parametrize(
    "timestamps,start,end,max_gap,fraction,valid",
    [
        ((0, 1, 2), 0, 2, 2, 1, True),
        ((0, 2), 0, 2, 2, 1, True),
        ((0, 2.01), 0, 2.01, 2, 1, False),
        ((1, 2), 0, 2, 2, 1, True),
        ((2.01, 3), 0, 3, 2, 1, False),
        ((0, 1), 0, 3.01, 2, 1, False),
        ((0, 0, 1), 0, 1, 2, 1, False),
        ((1, 0), 0, 1, 2, 1, False),
        ((), 0, 1, 2, 1, False),
        ((0, float("nan")), 0, 1, 2, 1, False),
        ((0, 2, 100), 0, 100, 100, 0.01, False),
    ],
)
def test_sampling_gaps_include_boundaries_and_delayed_interval_budget(
    timestamps,
    start,
    end,
    max_gap,
    fraction,
    valid,
):
    issues = gap_issues(
        timestamps, start, end, max_gap_s=max_gap, delayed_threshold_s=1, max_delayed_fraction=fraction
    )
    assert (not issues) is valid


def test_missing_telemetry_and_late_invalidity_prevent_early_pass(synthetic_run):
    contract, evidence = synthetic_run
    assert evaluate_run(contract, replace(evidence, gpu=())).exit_code == 2
    assert evaluate_run(contract, replace(evidence, residency=())).exit_code == 2
    late = (*evidence.host[:-1], replace(evidence.host[-1], ac_online=False))
    result = evaluate_run(contract, replace(evidence, host=late))
    assert result.exit_code == 2 and "ac_offline" in result.reasons


def test_preload_envelope_covers_the_idle_trace_not_just_one_clean_snapshot(synthetic_run):
    contract, evidence = synthetic_run
    gpu = tuple(replace(s, memory_used_mib=1000) if 8 <= s.timestamp < 10 else s for s in evidence.gpu)
    result = evaluate_run(contract, changed_residency(replace(evidence, gpu=gpu)))
    assert result.exit_code == 2 and "preload_vram_invalid" in result.reasons


@pytest.mark.parametrize("memory", [99, 156, 275, 901])
@pytest.mark.parametrize("location", ["summary", "idle_trace"])
def test_amendment_4_preload_guard_in_summary_and_full_idle_trace(synthetic_run, memory, location):
    contract, evidence = synthetic_run
    if location == "summary":
        evidence = replace(evidence, preload_memory_mib=memory)
    else:
        gpu = tuple(replace(s, memory_used_mib=memory) if 8 <= s.timestamp < 10 else s for s in evidence.gpu)
        evidence = replace(evidence, gpu=gpu)
    result = evaluate_run(contract, evidence)
    assert result.exit_code == (0 if 100 <= memory <= 900 else 2)
    assert ("preload_vram_invalid" in result.reasons) == (memory < 100 or memory > 900)


def test_arithmetic_overflow_is_a_typed_invalid_measurement():
    with pytest.raises(InvalidMeasurement):
        decode_rate(10**308, 1)


def test_finite_large_values_do_not_overflow_baseline_or_cv():
    assert baseline_rate((1e308,) * 30) == 1e308
    assert sample_cv_pct((1e308,) * 3) == 0


def test_attempt_threshold_uses_exact_server_ratio_without_epsilon():
    from ledger.perf_gate import attempt_passes

    # SYNTHETIC arithmetic equality: 6.27 is exactly 95/100 of decimal 6.6.
    records = (DecodeRecord("synthetic-boundary", 627, 100_000_000_000, 0, 100),)
    assert attempt_passes(records, 6.6)
    below = (replace(records[0], eval_duration_ns=100_000_000_001),)
    assert not attempt_passes(below, 6.6)


def test_competing_load_outranks_both_outcome_signals(synthetic_run):
    contract, evidence = synthetic_run
    evidence = changed_loaded_memory(changed_residency(evidence))
    host = list(evidence.host)
    for i in (50, 51):
        host[i] = replace(host[i], engines=(EngineActivity("synthetic-desktop", "copy", 6),))
    result = evaluate_run(contract, replace(evidence, host=tuple(host)))
    assert result.exit_code == 2 and "competing_gpu_load" in result.reasons
    assert set(result.signals) == {"residency_changed", "vram_envelope_exceeded"}


def test_unreadable_host_data_still_retains_readable_outcome_signals(synthetic_run):
    contract, evidence = synthetic_run
    evidence = changed_loaded_memory(changed_residency(evidence))
    host = (replace(evidence.host[0], free_ram_gib=None), *evidence.host[1:])
    result = evaluate_run(contract, replace(evidence, host=host))
    assert result.exit_code == 2
    assert set(result.signals) == {"residency_changed", "vram_envelope_exceeded"}


def test_warmup_requires_thermal_plateau_not_just_equal_decode_rates(synthetic_run):
    contract, evidence = synthetic_run
    gpu = tuple(replace(s, temperature_c=53) if s.timestamp >= 81 else s for s in evidence.gpu)
    result = assess_warmup(evidence.warmup, gpu, 11, contract.guards)
    assert not result.stable


def test_warmup_mean_drift_equality_passes(synthetic_run):
    contract, evidence = synthetic_run
    warmup = tuple(
        replace(r, eval_count=303 if i >= 10 else 300, eval_duration_ns=3_000_000_000)
        for i, r in enumerate(evidence.warmup)
    )
    # The final windows are exactly 100 and 101 tok/s: precisely 1% drift.
    assert assess_warmup(warmup, evidence.gpu, 11, contract.guards).stable


def test_warmup_uses_all_temperature_samples_in_each_window(synthetic_run):
    contract, evidence = synthetic_run
    # Request medians are [50, 50, 53] in the left window, but the median of
    # all left-window GPU samples is 53. The right window is uniformly 50.
    gpu = tuple(
        replace(s, temperature_c=53)
        if 60 <= s.timestamp < 63.25 or 67 <= s.timestamp < 70.25 or 74 <= s.timestamp < 81
        else s
        for s in evidence.gpu
    )
    assert not assess_warmup(evidence.warmup, gpu, 11, contract.guards).stable


def test_residency_window_ends_with_scored_work_not_later_diagnostics(synthetic_run):
    contract, evidence = synthetic_run
    gpu = (
        *evidence.gpu,
        *(replace(evidence.gpu[-1], timestamp=t / 4, memory_used_mib=2000) for t in range(697, 701)),
    )
    evidence = replace(
        evidence,
        monitor_end=175,
        gpu=gpu,
        host=(*evidence.host, replace(evidence.host[-1], timestamp=175)),
        residency=(*evidence.residency, ResidencySample(175, "SYNTHETIC-DIAGNOSTIC", "SYNTHETIC-SIZE")),
    )
    assert evaluate_run(contract, evidence).exit_code == 0


def test_unavailable_residency_with_whitespace_is_not_a_readable_mismatch(synthetic_run):
    contract, evidence = synthetic_run
    result = evaluate_run(contract, changed_residency(evidence, "model_size", " N/A "))
    assert result.exit_code == 2 and "residency_unreadable" in result.reasons


def test_delayed_gpu_budget_equality_is_allowed():
    timestamps = (0, *range(2, 201))  # One 2 s interval / 200 s = registered 0.01 budget.
    assert not gap_issues(timestamps, 0, 200, max_gap_s=2, delayed_threshold_s=1, max_delayed_fraction=0.01)


@pytest.mark.parametrize(
    "change", [{"stream": False}, {"raw": True}, {"concurrency": 2}, {"algorithm_version": "unknown"}]
)
def test_unregistered_protocol_does_not_silently_pass(synthetic_run, change):
    contract, evidence = synthetic_run
    contract = replace(contract, **change)
    result = evaluate_run(contract, replace(evidence, contract_sha256=contract.sha256))
    assert result.exit_code == 2 and "unsupported_protocol" in result.reasons
