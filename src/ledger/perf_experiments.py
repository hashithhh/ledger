"""Run 8B Gate 4 experiment aggregation, pre-registration §5-§6. Pure functions, no I/O.

Single-run decisions come only from the accepted core. This module counts and
classifies them with the registered experiment rules. Threshold equality
belongs to the less severe band; an infrastructure-invalid experiment is
INCOMPLETE, never PASS or KILL; a kill outranks AMBER.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction

from ledger.perf_contract import MemoryInterval, PerfContract, Residency
from ledger.perf_evidence import (
    BASELINE_BINDING_PREFIX,
    BASELINE_METHOD,
    L8_RUNS_PER_SESSION,
    L8_SESSIONS,
    baseline_provenance_issues,
    document_sha256,
    evidence_from_document,
)
from ledger.perf_gate import (
    REQUESTS_PER_ATTEMPT,
    InvalidMeasurement,
    _guard_issues,
    _valid_request,
    aggregate_attempt,
    baseline_rate,
    sample_cv_pct,
)

# Registered experiment numbers (pre-registration §5 "Separate sessions", §6 tables).
CV_TARGET_PCT, CV_KILL_PCT = 1.0, 3.0  # L8: worse CV <=1% target, >3% kills.
SPREAD_AMBER_PCT = 3.0  # Session spread (and L10 |offset from B|) >3% is AMBER.
L10_SESSIONS, L10_RUNS_PER_SESSION = 5, 4
L10_KILL_FALSE_BLOCKS, L10_AMBER_MIN = 5, 2  # >=5/20 kills; 2-4/20 AMBER; <=1/20 target.
MIN_CALENDAR_DAYS, MIN_SESSION_GAP = 3, timedelta(hours=4)
MIN_REBOOT_SESSIONS = MIN_NON_REBOOT_SESSIONS = 2
L9_PAIRS, L9_ROUNDS, L9_CATCH = 5, 5, 4  # Five calibration pairs, five rounds, caught in >=4/5.
L9_PAIR_ORDER = ("BC", "CB", "BC", "CB", "BC")
L9_GROSS_MIN_D, L9_SENSITIVITY_MAX_D, L9_BAND = 15.0, 10.0, (5.0, 10.0)
L9_MIN_ADJACENT_PP, L9_MIN_GRADED_DOSES = 2.0, 3
L9_CONTROL_DRIFT_PCT = 3.0  # A round whose control median differs from B by >3% is INCOMPLETE.


def slot_outcome(decision: dict) -> str:
    """Ruling 1: exit 2 is INCOMPLETE, never caught or a pass.

    A residency-only exit 1 is not decode detection (§6 L9); the speed decision
    (decode_regressed) is reported separately and alone counts as caught.
    """
    code = decision.get("exit_code")
    if code == 1:
        return "caught" if decision.get("decode_regressed") is True else "residency_only"
    if code == 0:
        return "not_caught"
    return "INCOMPLETE"


def loaded_window(evidence: dict) -> dict:
    """Ollama split/size pairs and whole-GPU memory from completed cold load to the end of scored work."""
    attempts = [a for a in evidence["attempts"] if a]
    end = attempts[-1][-1]["ended_at"] if attempts else evidence["monitor_end"]
    start = evidence["cold_completed_at"]
    pairs = {
        (s["processor_split"], s["model_size"])
        for s in evidence["residency"]
        if start <= s["timestamp"] <= end
    }
    memory = [s["memory_used_mib"] for s in evidence["gpu"] if start <= s["timestamp"] <= end]
    readable = [m for m in memory if type(m) is int]
    return {
        "residency": sorted([list(p) for p in pairs], key=lambda p: [str(x) for x in p]),
        "memory_min_mib": min(readable) if readable else None,
        "memory_max_mib": max(readable) if readable else None,
        "memory_unreadable": len(memory) - len(readable),
    }


def schedule_check(
    sessions: list[dict], *, expected: int, by_time: bool = False, boot_evidence: bool = False
) -> dict:
    """§5: >=3 calendar days, sessions >=4 h apart, >=2 after a reboot and >=2 not.

    Amendment 8 (owner, 2026-11-28): with `by_time` the counted sessions are ordered by `started_utc` (an
    excluded session's replacement keeps its label but runs later) and the labels must still be exactly
    1..expected. With `boot_evidence` every session carries `boot_id` from the owner's boot-log evidence:
    "rebooted" is then the code's meaning, *the machine booted since the previous counted session*, and that
    is what the reboot counts use; a declaration that disagrees is listed as a disclosure, not a problem.
    The first counted session has no previous session, so its declaration stands (the log cannot test it).
    Without `boot_evidence` the declarations are checked against the recorded boot identity as before; the
    boot id is compared when both sessions recorded one, else `boot_time`.
    """
    problems: list[str] = []
    if by_time:
        try:
            ordered = sorted(sessions, key=lambda s: datetime.fromisoformat(s["started_utc"]))
        except (KeyError, TypeError, ValueError):
            return {"ok": False, "problems": ["session times unreadable"]}
        if sorted(s["session"] for s in ordered) != list(range(1, expected + 1)):
            return {"ok": False, "problems": [f"expected sessions 1-{expected}"]}
    else:
        ordered = sorted(sessions, key=lambda s: s["session"])
        if [s["session"] for s in ordered] != list(range(1, expected + 1)):
            return {"ok": False, "problems": [f"expected sessions 1-{expected}"]}
    labels = [s["session"] for s in ordered]
    try:
        starts = [datetime.fromisoformat(s["started_utc"]) for s in ordered]
        ends = [datetime.fromisoformat(s["ended_utc"]) for s in ordered]
    except (KeyError, TypeError, ValueError):
        return {"ok": False, "problems": ["session times unreadable"]}
    if len({t.date() for t in starts}) < MIN_CALENDAR_DAYS:
        problems.append(f"sessions span fewer than {MIN_CALENDAR_DAYS} calendar days")
    for n in range(1, len(ordered)):
        if starts[n] - ends[n - 1] < MIN_SESSION_GAP:
            problems.append(f"session {labels[n]} starts less than 4 h after session {labels[n - 1]} ended")
    flags = [s.get("rebooted") for s in ordered]
    if any(f not in (True, False) for f in flags):
        problems.append("reboot declaration missing")
    disclosures: list[str] = []
    counted = list(flags)
    if boot_evidence:
        ids = [s.get("boot_id") for s in ordered]
        if any(not isinstance(i, str) or not i for i in ids):
            missing = [labels[n] for n, i in enumerate(ids) if not isinstance(i, str) or not i]
            problems.append(f"boot evidence missing for session(s) {missing}")
        else:
            for n in range(1, len(ordered)):
                counted[n] = ids[n] != ids[n - 1]
                if flags[n] in (True, False) and flags[n] != counted[n]:
                    disclosures.append(
                        f"session {labels[n]} declared rebooted={'yes' if flags[n] else 'no'}; the boot log "
                        f"shows {'a boot' if counted[n] else 'no boot'} since session {labels[n - 1]} "
                        "(disclosed; the boot log counts, Amendment 8)"
                    )
    else:
        for n in range(1, len(ordered)):
            a, b = ordered[n], ordered[n - 1]
            if a.get("boot_id") and b.get("boot_id"):
                changed = a["boot_id"] != b["boot_id"]
            else:
                changed = a.get("boot_time") != b.get("boot_time")
            if flags[n] in (True, False) and flags[n] != changed:
                problems.append(
                    f"session {labels[n]} reboot declaration disagrees with the recorded boot time"
                )
    if counted.count(True) < MIN_REBOOT_SESSIONS or counted.count(False) < MIN_NON_REBOOT_SESSIONS:
        problems.append("need at least two sessions after a reboot and two without")
    result: dict = {"ok": not problems, "problems": problems}
    if by_time or boot_evidence:
        result["order"] = labels
    if boot_evidence:
        result["rebooted_counted"] = dict(zip(labels, counted, strict=True))
        result["disclosures"] = disclosures
    return result


BOOT_EVIDENCE_FORMAT = "ledger-boot-evidence-v1"
BOOT_EVIDENCE_RULE = (
    "last-entry rule (Amendment 8 §3): a session belongs to the boot whose last journal entry is the first "
    "one at or after the session's start, after the previous boot's last entry; first entries are never used "
    "(the hardware clock runs in local time, so first entries are skewed until the clock syncs)"
)


def _from_usec(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1_000_000, tz=UTC)


def assign_boots(boots: list[dict], sessions: dict[str, dict]) -> dict:
    """Map each counted session folder to a boot from `journalctl --list-boots -o json` (Amendment 8 §4.1).

    Only `last_entry` is read. Boots are taken in journal index order and their last entries must rise with
    it; a session must also end before its boot's last entry (it ran inside that boot). Anything else is a
    problem, never a guess.
    """
    problems: list[str] = []
    try:
        ordered = sorted(boots, key=lambda b: int(b["index"]))
        lasts = [int(b["last_entry"]) for b in ordered]
        ids = [str(b["boot_id"]) for b in ordered]
    except (KeyError, TypeError, ValueError):
        return {"sessions": {}, "problems": ["boot list unreadable (index, boot_id, last_entry)"]}
    if any(b <= a for a, b in zip(lasts, lasts[1:], strict=False)):
        problems.append(
            "boot last entries do not rise with the journal index: the last-entry rule cannot apply"
        )
        return {"sessions": {}, "problems": problems}
    assigned: dict[str, dict] = {}
    for folder, doc in sorted(sessions.items()):
        try:
            start = datetime.fromisoformat(doc["started_utc"])
            end = datetime.fromisoformat(doc["ended_utc"])
        except (KeyError, TypeError, ValueError):
            problems.append(f"{folder}: session times unreadable")
            continue
        start_us = round(start.timestamp() * 1_000_000)
        end_us = round(end.timestamp() * 1_000_000)
        k = next((i for i, last in enumerate(lasts) if last >= start_us), None)
        if k is None:
            problems.append(
                f"{folder}: starts after the last boot's last entry (evidence captured too early)"
            )
            continue
        if lasts[k] < end_us:
            problems.append(f"{folder}: ends after its boot's last entry (the session would span a boot)")
            continue
        assigned[folder] = {
            "session": doc.get("session"),
            "started_utc": doc["started_utc"],
            "declared_rebooted": doc.get("rebooted"),
            "boot_id": ids[k],
            "boot_index": int(ordered[k]["index"]),
            "boot_last_entry_utc": _from_usec(lasts[k]).isoformat(),
            "previous_boot_last_entry_utc": _from_usec(lasts[k - 1]).isoformat() if k else None,
        }
    return {"sessions": assigned, "problems": problems}


def _exact(value: float) -> Fraction:
    """Decimal value as stored, like the core's B boundary: equality stays in the less severe band."""
    return Fraction(str(value))


def session_spread_pct(medians: list[float]) -> Fraction:
    exact = [_exact(m) for m in medians]
    return 100 * (max(exact) - min(exact)) / statistics.median(exact)


def offset_pct(value: float, baseline: float) -> Fraction:
    return 100 * (_exact(value) / _exact(baseline) - 1)


# L8 -------------------------------------------------------------------------
def l8_run_summary(document: dict) -> dict:
    """A valid L8 run passes every independent guard; only the unbound contract (no B yet) is reported."""
    core = document["core_decision"]
    rates = core["attempt_rates"]
    valid = (
        not document["infra"]
        and core["reasons"] == ["contract_unbound"]
        and len(rates) == 3
        and all(isinstance(r, float) for r in rates)
    )
    return {
        "session": document["session"],
        "run": document["run"],
        "valid": valid,
        "reasons": document["decision"]["reasons"],
        "attempt_rates": rates,
        "run_median_rate": statistics.median(rates) if valid else None,
        "evidence_sha256": document["evidence_sha256"],
        "loaded": document["loaded"],
    }


def l8_aggregate(
    summaries: list[dict], sessions: list[dict], *, by_time: bool = False, boot_evidence: bool = False
) -> dict:
    problems = []
    layout = sorted((s["session"], s["run"]) for s in summaries)
    if layout != [(n, r) for n in range(1, L8_SESSIONS + 1) for r in range(1, L8_RUNS_PER_SESSION + 1)]:
        problems.append("L8 needs sessions 1-5 with runs 1-2 each")
    problems += [
        f"session {s['session']} run {s['run']}: {s['reasons']}" for s in summaries if not s["valid"]
    ]
    schedule = schedule_check(sessions, expected=L8_SESSIONS, by_time=by_time, boot_evidence=boot_evidence)
    problems += schedule["problems"]
    report: dict = {"experiment": "L8", "problems": problems, "schedule": schedule}
    valid = [s for s in summaries if s["valid"]]
    if len(valid) == len(summaries) == L8_SESSIONS * L8_RUNS_PER_SESSION:
        rates = [r for s in valid for r in s["attempt_rates"]]
        by_session = defaultdict(list)
        for s in valid:
            by_session[s["session"]].append(s)
        session_medians = [
            statistics.median(x["run_median_rate"] for x in by_session[n]) for n in sorted(by_session)
        ]
        pairs = {tuple(p) for s in valid for p in s["loaded"]["residency"]}
        report.update(
            cv_runs_pct=sample_cv_pct([s["run_median_rate"] for s in valid]),
            cv_attempts_pct=sample_cv_pct(rates),
            within_session_cv_pct={
                n: sample_cv_pct([r for x in by_session[n] for r in x["attempt_rates"]])
                for n in sorted(by_session)
            },
            session_medians=session_medians,
            session_spread_pct=float(session_spread_pct(session_medians)),
            session_spread_over_amber=session_spread_pct(session_medians) > SPREAD_AMBER_PCT,
            residency_pairs=sorted([list(p) for p in pairs], key=str),
            memory_interval=[
                min(s["loaded"]["memory_min_mib"] for s in valid),
                max(s["loaded"]["memory_max_mib"] for s in valid),
            ],
        )
        report["worse_cv_pct"] = max(report["cv_runs_pct"], report["cv_attempts_pct"])
        report["residency_consistent"] = len(pairs) == 1 and all(
            isinstance(x, str) for x in next(iter(pairs))
        )
    if problems or "worse_cv_pct" not in report:
        report["verdict"] = "INCOMPLETE"
    elif report["worse_cv_pct"] > CV_KILL_PCT:
        report["verdict"] = "KILL"
    elif (
        report["worse_cv_pct"] > CV_TARGET_PCT
        or report["session_spread_over_amber"]
        or not report["residency_consistent"]
    ):
        report["verdict"] = "AMBER"
    else:
        report["verdict"] = "PASS"
    return report


def l8_binding(contract: PerfContract, summaries: list[dict], report: dict, run_manifest: dict) -> dict:
    """Only after an L8 PASS: B from the core's formula over the 30 rates; nothing typed by hand."""
    if report["verdict"] != "PASS":
        raise InvalidMeasurement("L8 is not PASS; B is not frozen or promoted")
    ordered = sorted(summaries, key=lambda s: (s["session"], s["run"]))
    provenance = {
        "method": BASELINE_METHOD,
        "registration_commit": contract.registration_commit,
        "l8_manifest_sha256": document_sha256(run_manifest),
        "runs": [
            {
                "session": s["session"],
                "evidence_sha256": s["evidence_sha256"],
                "attempt_rates": s["attempt_rates"],
            }
            for s in ordered
        ],
    }
    (split, size), (low, high) = report["residency_pairs"][0], report["memory_interval"]
    bound = replace(
        contract,
        baseline_decode_tps=baseline_rate([r for s in ordered for r in s["attempt_rates"]]),
        expected_residency=Residency(split, size),
        loaded_memory_interval=MemoryInterval(low, high),
        binding_reference=BASELINE_BINDING_PREFIX + document_sha256(provenance),
    )
    issues = baseline_provenance_issues(provenance, bound)
    if issues or not bound.bound:
        raise InvalidMeasurement(f"binding failed: {issues or 'contract not fully bound'}")
    return {"baseline_provenance": provenance, "bound_contract_snapshot": bound.to_snapshot()}


# L9 -------------------------------------------------------------------------
def calibration_attempt(document: dict, contract: PerfContract) -> dict:
    """One reset/cool/warm sequence then 12 slot-1 requests; guards from the core only."""
    problems = list(document["infra"])
    evidence_doc = document.get("evidence")
    rate, observed = None, []
    if evidence_doc is None:
        problems.append("no_evidence")
    else:
        try:
            evidence = evidence_from_document(evidence_doc)
            if len(evidence.attempts) != 1 or len(evidence.attempts[0]) != REQUESTS_PER_ATTEMPT:
                raise InvalidMeasurement("calibration needs one 12-request attempt")
            records = evidence.attempts[0]
            for j, record in enumerate(records, 1):
                _valid_request(record, contract.guards.request_timeout_s)
                if record.phase != "steady" or record.prompt_id != f"a1-p{j:02d}":
                    raise InvalidMeasurement("wrong phase or slot-1 manifest prompt")
            problems += _guard_issues(contract, evidence, records)
            rate = aggregate_attempt(records)
            observed = loaded_window(evidence_doc)["residency"]
        except (InvalidMeasurement, ValueError, TypeError, AttributeError) as exc:
            problems.append(f"invalid_measurement:{exc}")
    expected = contract.expected_residency
    verified = expected is not None and observed == [[expected.processor_split, expected.model_size]]
    return {
        "valid": not problems,
        "problems": problems,
        "rate": rate,
        "residency": observed,
        "residency_verified": verified,
    }


def dose_calibration(pairs: list[dict]) -> dict:
    """Pairs in registered order BC, CB, BC, CB, BC; d = 100 * (1 - R_C / R_B) per pair."""
    problems, ds = [], []
    if [p["order"] for p in pairs] != list(L9_PAIR_ORDER):
        problems.append("calibration needs five pairs in order BC, CB, BC, CB, BC")
    for n, p in enumerate(pairs, 1):
        b, c = p["unchanged"], p["injected"]
        if not (b["valid"] and c["valid"]):
            problems.append(f"pair {n} invalid")
            ds.append(None)
        else:
            ds.append(100 * (1 - c["rate"] / b["rate"]))
    readable = [d for d in ds if d is not None]
    return {
        "d": ds,
        "median_d": statistics.median(readable) if readable else None,
        "valid": not problems,
        "problems": problems,
        "residency_verified": bool(pairs) and all(p["injected"]["residency_verified"] for p in pairs),
    }


def detection_round(baseline: float, before: dict, slots: dict[str, dict], after: dict) -> dict:
    """Controls bracket each round; drift >3% from B makes every slot INCOMPLETE for attribution."""
    controls = [d.get("run_median_rate") for d in (before, after) if d.get("exit_code") in (0, 1)]
    attributable = len(controls) == 2 and all(isinstance(r, float) for r in controls)
    drift = None
    if attributable:
        exact = abs(100 * (statistics.median(_exact(r) for r in controls) / _exact(baseline) - 1))
        drift, attributable = float(exact), exact <= L9_CONTROL_DRIFT_PCT
    return {
        "control_drift_pct": drift,
        "attributable": attributable,
        "raw": {name: slot_outcome(d) for name, d in slots.items()},
        "slots": {name: slot_outcome(d) if attributable else "INCOMPLETE" for name, d in slots.items()},
    }


def _dose_slots(name: str, rounds: list[dict]) -> list[str]:
    return [r["slots"].get(name, "INCOMPLETE") for r in rounds]


def gross_verdict(name: str, calibration: dict, rounds: list[dict]) -> dict:
    """Gross control: the >=15% criterion applies only once the effect is established."""
    slots = _dose_slots(name, rounds)
    caught = slots.count("caught")
    row = {"dose": name, "slots": slots, "caught": caught, "median_d": calibration["median_d"]}
    if len(rounds) != L9_ROUNDS or "INCOMPLETE" in slots or not calibration["valid"]:
        return row | {"verdict": "INCOMPLETE"}
    if not calibration["residency_verified"] or calibration["median_d"] < L9_GROSS_MIN_D:
        return row | {"verdict": "NOT_ESTABLISHED"}  # Criterion not applied; outcomes still reported.
    return row | {"verdict": "PASS" if caught >= L9_CATCH else "KILL"}


def _quartiles(values: list[float]) -> tuple[float, float]:
    q = statistics.quantiles(values, n=4, method="inclusive")  # Linear interpolation (§6).
    return q[0], q[2]


def sensitivity_eligibility(doses: list[dict]) -> dict:
    """>=3 distinct nonzero doses, medians strictly increasing by severity, adjacent >=2 pp, IQRs disjoint."""
    ordered = sorted(doses, key=lambda d: d["severity_order"])
    problems = []
    medians = [d["calibration"]["median_d"] for d in ordered]
    if len(ordered) < L9_MIN_GRADED_DOSES or any(m is None or m <= 0 for m in medians):
        problems.append("need at least three distinct nonzero achieved doses")
    else:
        for left, right in zip(ordered, ordered[1:], strict=False):
            a, b = left["calibration"], right["calibration"]
            if not b["median_d"] > a["median_d"]:
                problems.append(f"{right['name']} median does not exceed {left['name']}")
            elif b["median_d"] - a["median_d"] < L9_MIN_ADJACENT_PP:
                problems.append(f"{left['name']}->{right['name']} medians differ by <2 pp")
            if not _quartiles(a["d"])[1] < _quartiles(b["d"])[0]:
                problems.append(f"{left['name']}/{right['name']} interquartile ranges overlap")
    return {"eligible": not problems, "problems": problems}


def sensitivity_verdict(doses: list[dict], rounds: list[dict]) -> dict:
    """§6 L9-v2 sensitivity: unbound or untested is INCOMPLETE, never a sensitivity PASS."""
    if not doses:
        return {
            "verdict": "INCOMPLETE",
            "problems": ["no sensitivity candidate is bound (registered prediction)"],
        }
    rows = []
    for dose in doses:
        slots = _dose_slots(dose["name"], rounds)
        rows.append(
            {
                "dose": dose["name"],
                "median_d": dose["calibration"]["median_d"],
                "slots": slots,
                "caught": slots.count("caught"),
            }
        )
    incomplete = any("INCOMPLETE" in r["slots"] for r in rows)
    if len(rounds) != L9_ROUNDS or incomplete or not all(d["calibration"]["valid"] for d in doses):
        return {"verdict": "INCOMPLETE", "rows": rows, "problems": ["incomplete slots or calibration"]}
    eligibility = sensitivity_eligibility(doses)
    if not eligibility["eligible"]:
        return {
            "verdict": "KILL",
            "rows": rows,
            "problems": eligibility["problems"],
        }  # No viable graded candidate.
    if any(r["median_d"] >= L9_GROSS_MIN_D and r["caught"] < L9_CATCH for r in rows):
        return {"verdict": "KILL", "rows": rows, "problems": ["an eligible dose >=15% was caught in <4/5"]}
    if not any(L9_BAND[0] < r["median_d"] <= L9_BAND[1] for r in rows):
        return {"verdict": "INCOMPLETE", "rows": rows, "problems": ["no tested eligible dose in (5%, 10%]"]}
    caught = sorted(r["median_d"] for r in rows if r["caught"] >= L9_CATCH)
    if caught and caught[0] <= L9_SENSITIVITY_MAX_D:
        return {"verdict": "PASS", "rows": rows, "problems": [], "smallest_caught_d": caught[0]}
    return {"verdict": "AMBER", "rows": rows, "problems": ["smallest caught dose exceeds 10%"]}


# L10 ------------------------------------------------------------------------
def clopper_pearson(k: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    """Exact two-sided binomial interval by bisection on the binomial CDF."""
    if n <= 0:
        return 0.0, 1.0

    def cdf(p: float, upto: int) -> float:
        return math.fsum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(upto + 1))

    def solve(f, target):  # f increases with p.
        lo, hi = 0.0, 1.0
        for _ in range(200):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if f(mid) < target else (lo, mid)
        return (lo + hi) / 2

    lower = 0.0 if k == 0 else solve(lambda p: 1 - cdf(p, k - 1), alpha / 2)
    upper = 1.0 if k == n else solve(lambda p: -cdf(p, k), -alpha / 2)
    return lower, upper


def one_sided_upper(k: int, n: int, alpha: float = 0.05) -> float:
    return clopper_pearson(k, n, 2 * alpha)[1]


def l10_aggregate(slots: list[dict], baseline: float, sessions: list[dict], *, by_time: bool = False) -> dict:
    """20 scheduled runs (5 x 4) against the frozen B; any exit-2 slot makes the row INCOMPLETE."""
    problems = []
    ordered = sorted(slots, key=lambda s: (s["session"], s["slot"]))
    if [(s["session"], s["slot"]) for s in ordered] != [
        (n, k) for n in range(1, L10_SESSIONS + 1) for k in range(1, L10_RUNS_PER_SESSION + 1)
    ]:
        problems.append("L10 needs sessions 1-5 with slots 1-4 each")
    # Amendment 7 §7.1 (owner, 2026-11-28): a slot never started because the pre-run cool wait timed out is
    # excluded: neither a pass nor a false block. Only valid slots count; fewer than 20 valid slots needs a
    # replacement L10 session, so the row stays INCOMPLETE until one is run.
    excluded = sum(
        s["decision"]["exit_code"] == 2 and s["decision"]["reasons"] == ["gpu_cool_timeout"] for s in ordered
    )
    exit2 = sum(s["decision"]["exit_code"] not in (0, 1) for s in ordered) - excluded
    if exit2:
        problems.append(f"{exit2} infrastructure-invalid slot(s): the 20-run target is INCOMPLETE")
    blocks = [s for s in ordered if s["decision"]["exit_code"] == 1]
    valid = [s for s in ordered if s["decision"]["exit_code"] in (0, 1)]
    if excluded:
        problems.append(
            f"{excluded} slot(s) excluded (gpu_cool_timeout, neither pass nor false block); "
            f"{len(valid)} valid of {L10_SESSIONS * L10_RUNS_PER_SESSION}: "
            "a replacement L10 session is required"
        )
    schedule = schedule_check(sessions, expected=L10_SESSIONS, by_time=by_time)
    problems += schedule["problems"]
    if by_time and "order" in schedule:
        # Chronological report (pre-registration: "chronological results"): session start order, then slot.
        rank = {label: n for n, label in enumerate(schedule["order"])}
        ordered = sorted(ordered, key=lambda s: (rank.get(s["session"], len(rank)), s["slot"]))
    by_session = defaultdict(list)
    for s in valid:
        if isinstance(s["decision"].get("run_median_rate"), float):
            by_session[s["session"]].append(s["decision"]["run_median_rate"])
    medians = [statistics.median(by_session[n]) for n in sorted(by_session)]
    offsets = {n: offset_pct(statistics.median(by_session[n]), baseline) for n in sorted(by_session)}
    spread = session_spread_pct(medians) if medians else None
    report = {
        "experiment": "L10",
        "chronological": [
            {
                "session": s["session"],
                "slot": s["slot"],
                "exit_code": s["decision"]["exit_code"],
                "reasons": s["decision"]["reasons"],
                "outcome": slot_outcome(s["decision"]),
            }
            for s in ordered
        ],
        "false_blocks": len(blocks),
        "valid_runs": len(valid),
        "exit_2": exit2,
        "excluded_cool_timeout": excluded,
        "false_blocks_residency": sum("residency_changed" in s["decision"]["reasons"] for s in blocks),
        "false_blocks_decode": sum("decode_regressed" in s["decision"]["reasons"] for s in blocks),
        "interval_95": clopper_pearson(len(blocks), len(valid)),
        "one_sided_upper_95": one_sided_upper(len(blocks), len(valid)),
        "session_medians": medians,
        "session_spread_pct": None if spread is None else float(spread),
        "session_offsets_pct": {n: float(o) for n, o in offsets.items()},
        "schedule": schedule,
        "problems": problems,
    }
    if problems:
        report["verdict"] = "INCOMPLETE"
    elif len(blocks) >= L10_KILL_FALSE_BLOCKS:
        report["verdict"] = "KILL"
    elif (
        len(blocks) >= L10_AMBER_MIN
        or (spread is not None and spread > SPREAD_AMBER_PCT)
        or any(abs(o) > SPREAD_AMBER_PCT for o in offsets.values())
    ):
        report["verdict"] = "AMBER"
    else:
        report["verdict"] = "PASS"
    return report
