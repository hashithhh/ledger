"""Gate 4 experiment rules (pre-registration §5-§6); invented decisions, CORRECTNESS ONLY."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from statistics import median

import pytest

from ledger.perf_contract import MemoryInterval, PerfContract, Residency
from ledger.perf_experiments import (
    assign_boots,
    clopper_pearson,
    detection_round,
    gross_verdict,
    l8_aggregate,
    l10_aggregate,
    one_sided_upper,
    schedule_check,
    sensitivity_eligibility,
    sensitivity_verdict,
    slot_outcome,
)
from ledger.perf_manifest import CANDIDATES_FORMAT, verify_candidates

ZONE = timezone(timedelta(hours=5, minutes=30))
START = datetime(2026, 11, 2, 9, 0, tzinfo=ZONE)


def decision(code, *, decode=None, rate=60.0, reasons=None):
    default = {0: ["passed"], 1: ["decode_regressed"], 2: ["ac_offline"]}[code]
    return {
        "exit_code": code,
        "decode_regressed": decode,
        "run_median_rate": rate,
        "reasons": reasons or default,
    }


# Ruling 1 ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "item,expected",
    [
        (decision(2, decode=True), "INCOMPLETE"),  # Even a slow exit-2 run is never "caught".
        (decision(2, decode=False), "INCOMPLETE"),
        (decision(1, decode=True), "caught"),
        (decision(1, decode=False, reasons=["residency_changed"]), "residency_only"),
        (
            decision(1, decode=True, reasons=["residency_changed"]),
            "caught",
        ),  # Speed decision reported separately.
        (decision(0, decode=False), "not_caught"),
        ({}, "INCOMPLETE"),
    ],
)
def test_slot_outcome_never_counts_exit_2_as_caught_or_passed(item, expected):
    assert slot_outcome(item) == expected


def rounds(*outcomes, name="dose"):
    return [{"slots": {name: o}} for o in outcomes]


CALIBRATED = {"valid": True, "residency_verified": True, "median_d": 20.0}


def test_gross_row_with_an_exit_2_slot_is_incomplete_not_pass():
    assert gross_verdict("dose", CALIBRATED, rounds(*["caught"] * 5))["verdict"] == "PASS"
    row = gross_verdict("dose", CALIBRATED, rounds("caught", "caught", "caught", "caught", "INCOMPLETE"))
    assert row["verdict"] == "INCOMPLETE" and row["caught"] == 4
    row = gross_verdict(
        "dose", CALIBRATED, rounds("caught", "caught", "not_caught", "not_caught", "INCOMPLETE")
    )
    assert row["verdict"] == "INCOMPLETE"  # Not a KILL either: an invalid experiment has no kill verdict.
    killed = gross_verdict("dose", CALIBRATED, rounds(*["caught"] * 3, "not_caught", "residency_only"))
    assert killed["verdict"] == "KILL"  # A residency-only exit 1 is not decode detection.
    assert (
        gross_verdict("dose", CALIBRATED, rounds(*["caught"] * 4))["verdict"] == "INCOMPLETE"
    )  # Four rounds.


def test_gross_criterion_applies_only_once_the_effect_is_established():
    small = CALIBRATED | {"median_d": 14.99}
    assert gross_verdict("dose", small, rounds(*["not_caught"] * 5))["verdict"] == "NOT_ESTABLISHED"
    boundary = gross_verdict("dose", CALIBRATED | {"median_d": 15.0}, rounds(*["caught"] * 4, "not_caught"))
    assert boundary["verdict"] == "PASS"
    unverified = CALIBRATED | {"residency_verified": False}
    assert gross_verdict("dose", unverified, rounds(*["caught"] * 5))["verdict"] == "NOT_ESTABLISHED"
    invalid = CALIBRATED | {"valid": False}
    assert gross_verdict("dose", invalid, rounds(*["caught"] * 5))["verdict"] == "INCOMPLETE"


def test_control_drift_or_invalid_control_makes_the_round_incomplete():
    slots = {"dose": decision(1, decode=True)}
    assert detection_round(60.0, decision(0, rate=61.8), slots, decision(0, rate=61.8))["slots"] == {
        "dose": "caught"
    }
    drift = detection_round(60.0, decision(0, rate=61.81), slots, decision(0, rate=61.81))
    assert drift["slots"] == {"dose": "INCOMPLETE"} and drift["raw"] == {"dose": "caught"}
    broken = detection_round(60.0, decision(2), slots, decision(0))
    assert broken["slots"] == {"dose": "INCOMPLETE"}


def dose(name, order, ds, valid=True):
    return {
        "name": name,
        "severity_order": order,
        "calibration": {"d": ds, "median_d": median(ds), "valid": valid},
    }


def test_sensitivity_unbound_is_incomplete_and_eligibility_follows_the_registered_rule():
    assert sensitivity_verdict([], [])["verdict"] == "INCOMPLETE"
    graded = [
        dose("a", 1, [6, 6.5, 7, 7.5, 8]),
        dose("b", 2, [10, 10.5, 11, 11.5, 12]),
        dose("c", 3, [16] * 5),
    ]
    assert sensitivity_eligibility(graded)["eligible"]
    close = [dose("a", 1, [6] * 5), dose("b", 2, [7.5] * 5), dose("c", 3, [16] * 5)]
    assert "differ by <2 pp" in sensitivity_eligibility(close)["problems"][0]
    overlap = [dose("a", 1, [5, 6, 7, 11, 13]), dose("b", 2, [9, 10, 11, 12, 13]), dose("c", 3, [20] * 5)]
    assert any("overlap" in p for p in sensitivity_eligibility(overlap)["problems"])
    rounds_ = [{"slots": {"a": "caught", "b": "caught", "c": "caught"}} for _ in range(5)]
    assert sensitivity_verdict(graded, rounds_)["verdict"] == "PASS"
    rounds_[2]["slots"]["a"] = "INCOMPLETE"
    assert sensitivity_verdict(graded, rounds_)["verdict"] == "INCOMPLETE"


# L10 --------------------------------------------------------------------------
def sessions(n=5, *, days=1, reboots=(1, 3)):
    result, boot = [], START - timedelta(minutes=10)
    for s in range(1, n + 1):
        start = START + timedelta(days=(s - 1) * days)
        if s in reboots:
            boot = start - timedelta(minutes=10)
        result.append(
            {
                "session": s,
                "started_utc": start.isoformat(),
                "ended_utc": (start + timedelta(hours=1)).isoformat(),
                "boot_time": boot.isoformat(),
                "rebooted": s in reboots,
            }
        )
    return result


def slots(codes, rate=60.0):
    return [
        {"session": 1 + i // 4, "slot": 1 + i % 4, "decision": decision(c, decode=c == 1, rate=rate)}
        for i, c in enumerate(codes)
    ]


def test_l10_any_exit_2_slot_is_incomplete_and_bands_follow_the_registration():
    assert l10_aggregate(slots([0] * 20), 60.0, sessions())["verdict"] == "PASS"
    assert l10_aggregate(slots([1] + [0] * 19), 60.0, sessions())["verdict"] == "PASS"  # <=1/20 target.
    report = l10_aggregate(slots([2] + [0] * 19), 60.0, sessions())
    assert report["verdict"] == "INCOMPLETE" and report["exit_2"] == 1 and report["valid_runs"] == 19
    assert l10_aggregate(slots([1, 1] + [0] * 18), 60.0, sessions())["verdict"] == "AMBER"
    assert l10_aggregate(slots([1] * 5 + [0] * 15), 60.0, sessions())["verdict"] == "KILL"
    assert (
        l10_aggregate(slots([0] * 20), 58.0, sessions())["verdict"] == "AMBER"
    )  # Session offset >3% from B.
    # Session median 61.8 against B 60.0 is exactly +3% in decimal: the less severe band
    # (binary floating point computes 3.0000000000000027).
    assert l10_aggregate(slots([0] * 20, rate=61.8), 60.0, sessions())["verdict"] == "PASS"
    assert l10_aggregate(slots([0] * 20, rate=61.81), 60.0, sessions())["verdict"] == "AMBER"


def test_l10_a_missing_or_duplicate_slot_is_incomplete():
    layout = "L10 needs sessions 1-5 with slots 1-4 each"
    missing = l10_aggregate(slots([0] * 20)[:-1], 60.0, sessions())  # 19 clean slots would otherwise PASS.
    assert missing["verdict"] == "INCOMPLETE" and layout in missing["problems"]
    twenty = slots([0] * 20)
    duplicate = l10_aggregate(twenty + twenty[:1], 60.0, sessions())
    assert duplicate["verdict"] == "INCOMPLETE" and layout in duplicate["problems"]


def test_exact_binomial_bounds_match_the_registration_note():
    low, high = clopper_pearson(0, 20)
    assert low == 0.0 and high == pytest.approx(1 - 0.025 ** (1 / 20), abs=1e-9)
    assert one_sided_upper(0, 20) == pytest.approx(0.139, abs=0.001)  # "about 13.9%" (§6).
    low, high = clopper_pearson(5, 20)
    assert 0.08 < low < 0.09 and 0.49 < high < 0.50


def test_schedule_rules():
    assert schedule_check(sessions(), expected=5)["ok"]
    assert "fewer than 3 calendar days" in schedule_check(sessions(days=0), expected=5)["problems"][0]
    problems = schedule_check(sessions(reboots=(1,)), expected=5)["problems"]
    assert any("two sessions after a reboot" in p for p in problems)
    lying = sessions()
    lying[1]["rebooted"] = True  # Declared a reboot, but the boot time did not change.
    assert any("disagrees" in p for p in schedule_check(lying, expected=5)["problems"])


def test_l10_a_cool_timeout_slot_is_excluded_not_a_pass_or_false_block():
    """Amendment 7 §7.1: neither pass nor false block; under 20 valid slots needs a replacement session."""
    codes = slots([0] * 20)
    codes[5]["decision"] = decision(2, reasons=["gpu_cool_timeout"]) | {"run_median_rate": None}
    report = l10_aggregate(codes, 60.0, sessions())
    assert report["verdict"] == "INCOMPLETE" and report["valid_runs"] == 19 and report["false_blocks"] == 0
    assert report["excluded_cool_timeout"] == 1 and report["exit_2"] == 0
    assert any("replacement L10 session is required" in p for p in report["problems"])
    assert not any("infrastructure-invalid" in p for p in report["problems"])
    other = slots([0] * 20)
    other[5]["decision"] = decision(2)  # Any other exit 2 stays an infrastructure-invalid slot.
    report = l10_aggregate(other, 60.0, sessions())
    assert report["exit_2"] == 1 and report["excluded_cool_timeout"] == 0


# Amendment 8 ------------------------------------------------------------------
def replaced(*, gap_hours=5):
    """Sessions 1, 2, 3, 5 on days 0-3 and a replacement labelled 4 run after 5 the same day."""
    result = sessions()
    four = result.pop(3)
    five = result[3]
    start = datetime.fromisoformat(five["ended_utc"]) + timedelta(hours=gap_hours)
    four |= {
        "started_utc": start.isoformat(),
        "ended_utc": (start + timedelta(hours=1)).isoformat(),
        "boot_time": five["boot_time"],
        "rebooted": False,
    }
    return result + [four]


def test_schedule_orders_a_later_lower_label_by_time():
    by_label = schedule_check(replaced(), expected=5)
    assert not by_label["ok"]  # Label order puts the late session 4 before 5: the gaps read wrong.
    by_time = schedule_check(replaced(), expected=5, by_time=True)
    assert by_time["ok"] and by_time["order"] == [1, 2, 3, 5, 4]
    close = schedule_check(replaced(gap_hours=3), expected=5, by_time=True)
    assert "session 4 starts less than 4 h after session 5 ended" in close["problems"]
    missing = [s for s in replaced() if s["session"] != 2]
    assert schedule_check(missing, expected=5, by_time=True)["problems"] == ["expected sessions 1-5"]


def with_boots(docs, ids):
    return [d | {"boot_id": i} for d, i in zip(docs, ids, strict=True)]


def test_boot_evidence_counts_the_log_and_discloses_a_disagreeing_declaration():
    docs = replaced()  # Time order 1, 2, 3, 5, 4; declared reboots at 1 and 3.
    docs[2]["rebooted"] = False  # Session 3: declared no, but the log shows a boot (the real session 3 case).
    docs[3]["rebooted"] = True
    ids = ["a", "a", "b", "c", "c"]  # Boots change before 3 and before 5.
    plain = schedule_check(docs, expected=5, by_time=True)  # Old path: recorded boot_time vs declarations.
    assert any("disagrees" in p for p in plain["problems"])
    result = schedule_check(with_boots(docs, ids), expected=5, by_time=True, boot_evidence=True)
    assert result["ok"], result["problems"]
    assert result["rebooted_counted"] == {1: True, 2: False, 3: True, 5: True, 4: False}
    (disclosure,) = result["disclosures"]
    assert disclosure.startswith("session 3 declared rebooted=no; the boot log shows a boot since session 2")
    too_few = schedule_check(with_boots(docs, ["a"] * 5), expected=5, by_time=True, boot_evidence=True)
    assert "need at least two sessions after a reboot and two without" in too_few["problems"]
    gap = schedule_check(
        with_boots(docs, ["a", "a", None, "c", "c"]), expected=5, by_time=True, boot_evidence=True
    )
    assert "boot evidence missing for session(s) [3]" in gap["problems"]


def test_without_evidence_a_recorded_boot_id_is_compared_before_boot_time():
    docs = sessions()
    for d in docs:
        d["boot_time"] = "2026-11-02T08:50:00+05:30"  # btime can move by a second; the boot id does not.
    for d, i in zip(docs, ["a", "a", "b", "b", "b"], strict=True):
        d["boot_id"] = i
    assert schedule_check(docs, expected=5)["ok"]


def _usec(dt):
    return round(dt.timestamp() * 1_000_000)


def test_last_entry_rule_ignores_skewed_first_entries():
    skew = timedelta(hours=5, minutes=30)  # RTC in local time: first entries run 5 h 30 min ahead.
    s1 = {
        "session": 1,
        "started_utc": START.isoformat(),
        "ended_utc": (START + timedelta(hours=1)).isoformat(),
    }
    later = START + timedelta(days=1)
    s2 = {
        "session": 2,
        "started_utc": later.isoformat(),
        "ended_utc": (later + timedelta(hours=1)).isoformat(),
    }
    boots = [
        {
            "index": -2,
            "boot_id": "old",
            "first_entry": _usec(START - timedelta(days=2) + skew),
            "last_entry": _usec(START - timedelta(minutes=8)),
        },
        {
            "index": -1,
            "boot_id": "one",
            "first_entry": _usec(START - timedelta(minutes=5) + skew),
            "last_entry": _usec(later - timedelta(hours=3)),
        },
        {
            "index": 0,
            "boot_id": "two",
            "first_entry": _usec(later - timedelta(hours=2) + skew),
            "last_entry": _usec(later + timedelta(hours=4)),
        },
    ]
    result = assign_boots(boots, {"f1": s1, "f2": s2})
    assert result["problems"] == []
    assert result["sessions"]["f1"]["boot_id"] == "one" and result["sessions"]["f1"]["boot_index"] == -1
    assert result["sessions"]["f2"]["boot_id"] == "two"
    # A first-entry rule would have put session 1 in boot -2: its skewed first entry is after the start.
    assert boots[1]["first_entry"] > _usec(START)


def test_last_entry_rule_refuses_to_guess():
    s = {
        "session": 1,
        "started_utc": START.isoformat(),
        "ended_utc": (START + timedelta(hours=1)).isoformat(),
    }
    early = [{"index": 0, "boot_id": "x", "first_entry": 0, "last_entry": _usec(START - timedelta(hours=1))}]
    assert "evidence captured too early" in assign_boots(early, {"f": s})["problems"][0]
    span = [
        {"index": 0, "boot_id": "x", "first_entry": 0, "last_entry": _usec(START + timedelta(minutes=30))}
    ]
    assert "span a boot" in assign_boots(span, {"f": s})["problems"][0]
    unordered = [
        {"index": -1, "boot_id": "x", "first_entry": 0, "last_entry": 20},
        {"index": 0, "boot_id": "y", "first_entry": 0, "last_entry": 10},
    ]
    assert "do not rise" in assign_boots(unordered, {"f": s})["problems"][0]
    assert "unreadable" in assign_boots([{"index": 0}], {"f": s})["problems"][0]


# L8 ---------------------------------------------------------------------------
def l8_runs(medians):
    return [
        {
            "session": 1 + i // 2,
            "run": 1 + i % 2,
            "valid": True,
            "reasons": ["contract_unbound"],
            "attempt_rates": [m, m, m],
            "run_median_rate": m,
            "evidence_sha256": f"{i:064x}",
            "loaded": {"residency": [["S", "Z"]], "memory_min_mib": 4400, "memory_max_mib": 4410},
        }
        for i, m in enumerate(medians)
    ]


def test_l8_verdict_bands():
    assert l8_aggregate(l8_runs([60.0] * 10), sessions())["verdict"] == "PASS"
    assert l8_aggregate(l8_runs([60.0, 61.5] * 5), sessions())["verdict"] == "AMBER"  # 1% < CV <= 3%.
    assert l8_aggregate(l8_runs([60.0, 64.5] * 5), sessions())["verdict"] == "KILL"
    invalid = l8_runs([60.0] * 10)
    invalid[3] |= {"valid": False, "reasons": ["ac_offline"]}
    assert l8_aggregate(invalid, sessions())["verdict"] == "INCOMPLETE"
    spread = l8_aggregate(l8_runs([60.0] * 4 + [61.9] * 6), sessions())
    assert spread["session_spread_pct"] > 3 and spread["verdict"] in {"AMBER", "KILL"}
    mixed = l8_runs([60.0] * 10)
    mixed[0]["loaded"] = {"residency": [["OTHER", "Z"]], "memory_min_mib": 4400, "memory_max_mib": 4410}
    assert l8_aggregate(mixed, sessions())["verdict"] == "AMBER"  # Split/size inconsistent: no B promotion.


# L9 candidates ------------------------------------------------------------------
def frozen():
    return PerfContract.windows(
        expected_residency=Residency("ollama-ps-text/v1:100% GPU", "ollama-ps-text/v1:3.9 GB"),
        loaded_memory_interval=MemoryInterval(4400, 4410),
        baseline_decode_tps=60.0,
        model_export_sha256="a" * 64,
        client_config_sha256="b" * 64,
        power_settings_sha256="c" * 64,
        performance_mode="SYNTHETIC",
        process_allowlist=("synthetic",),
        cuda_guard_reference="SYNTHETIC",
        binding_reference="baseline-provenance:sha256:" + "d" * 64,
    )


def candidate_manifest(contract):
    entry = {
        "name": "num_gpu=24",
        "kind": "gross",
        "severity_order": 1,
        "contract_snapshot": contract.to_snapshot(),
    }
    return {"format": CANDIDATES_FORMAT, "registration_commit": "5892565", "candidates": [entry]}


def test_candidates_keep_b_and_its_binding_and_change_only_injection_fields():
    base = frozen()
    dose_contract = replace(base, num_gpu=24, loaded_memory_interval=MemoryInterval(3250, 3260))
    selected, problems = verify_candidates(candidate_manifest(dose_contract), base, kind="gross")
    assert problems == [] and selected[0]["name"] == "num_gpu=24"
    for change in ({"baseline_decode_tps": 50.0}, {"binding_reference": "x"}, {"seed": 2}):
        _, problems = verify_candidates(
            candidate_manifest(replace(dose_contract, **change)), base, kind="gross"
        )
        assert problems and "changes pinned fields" in problems[0]
    assert verify_candidates(candidate_manifest(dose_contract), base, kind="sensitivity") == ([], [])
