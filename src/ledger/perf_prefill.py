"""Registered report-only prefill subrun. No I/O on import, no contribution to decode gates."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

from ledger.perf_contract import PerfContract
from ledger.perf_gate import InvalidMeasurement, _guard_issues, prefill_rate, sample_cv_pct
from ledger.perf_preflight import client_config_sha256
from ledger.perf_protocol import Abort, _check, manifest_sha256, run_once

PROMPTS = Path(__file__).with_name("perf_prefill_prompts.json")


def prefill_prompts(contract):
    if (
        contract.num_ctx,
        contract.seed,
        contract.temperature,
        contract.num_gpu,
        contract.keep_alive,
        contract.stream,
        contract.raw,
        contract.concurrency,
        contract.prefill_num_predict,
    ) != (8192, 1, 0.0, -1, "10m", True, False, 1, 40):
        raise ValueError("prefill request pins differ from the registered arm")
    data = json.loads(PROMPTS.read_text(encoding="utf-8"))
    if set(data) != {"instruction", "paragraph_with_space", "repeat", "measured_ids", "warmup_ids"}:
        raise ValueError("prefill prompt file keys differ")
    if data["measured_ids"] != [f"L{i}" for i in range(1, 6)] or data["warmup_ids"] != [
        f"W{i:02d}" for i in range(1, 11)
    ]:
        raise ValueError("prefill prompt IDs differ")

    def build(ids):
        return [
            {
                "id": i,
                "prompt": i
                + " "
                + data["instruction"]
                + "\n"
                + data["paragraph_with_space"] * data["repeat"],
            }
            for i in ids
        ]

    measured, warmup = build(data["measured_ids"]), build(data["warmup_ids"])
    if (
        manifest_sha256(measured) != contract.prefill_manifest_sha256
        or contract.prefill_manifest_sha256 != PerfContract().prefill_manifest_sha256
    ):
        raise ValueError("prefill prompt manifest hash mismatch")
    return measured, warmup


def fresh_result(terminal):
    total, cached, duration = (
        terminal.get(k) for k in ("prompt_eval_count", "prompt_eval_cached_count", "prompt_eval_duration")
    )
    valid = (
        type(total) is int
        and total >= 0
        and type(cached) is int
        and 0 <= cached <= total
        and type(duration) is int
        and duration > 0
    )
    rate = prefill_rate(total, cached, duration)
    return {
        "prompt_eval_count": total,
        "prompt_eval_cached_count": cached,
        "prompt_eval_duration": duration,
        "fresh_token_rate": rate,
        "rate_label": "UNVERIFIED",
        "rate_status": "UNVERIFIED"
        if rate is not None
        else "N/A"
        if valid and cached == total
        else "UNAVAILABLE",
        "cache_fraction": cached / total if valid and total else None,
        "counts_readable": valid,
    }


def collect_prefill(env, capture, measured, warmup):
    report = {
        "status": "INCOMPLETE",
        "label": "REPORT ONLY - UNVERIFIED - NOT GATE EVIDENCE",
        "warmup_rule_met_unverified": False,
        "warmup": [],
        "measured": [],
        "issues": [],
    }
    capture.meta["report_only_prefill"] = report  # Keep partial data even if a request aborts.
    original = env.collector.contract
    arm = replace(original, num_predict=original.prefill_num_predict)
    arm = replace(arm, client_config_sha256=client_config_sha256(arm))
    env.collector.contract = arm
    records, rates = [], []

    def request(item, phase, target):
        _check(env)
        result = env.collector.generate(item["id"], item["prompt"], phase=phase)
        row = result.artifact() | fresh_result(result.terminal or {})
        target.append(row)
        records.append(result.as_decode_record())
        if result.error:
            raise Abort("prefill_request_failed:" + result.error)
        _check(env)
        return row

    try:
        for item in warmup:
            row = request(item, "prefill_warmup", report["warmup"])
            rates.append(row["fresh_token_rate"])
            if len(rates) >= 3 and all(r is not None for r in rates[-3:]) and sample_cv_pct(rates[-3:]) <= 5:
                report["warmup_rule_met_unverified"] = True
                break
        if not report["warmup_rule_met_unverified"]:
            report["issues"].append("prefill_warmup_incomplete")
            return records
        for item in measured:
            request(item, "prefill_measured", report["measured"])
        if all(row["counts_readable"] for row in report["measured"]):
            report["status"] = "COMPLETE"
        else:
            report["issues"].append("prefill_counts_unavailable")
        return records
    finally:
        env.collector.contract = original


def run_prefill(env):
    measured, warmup = prefill_prompts(env.contract)  # Refuse before any request.
    records = []

    def diagnostic(environment, capture):
        records.extend(collect_prefill(environment, capture, measured, warmup))

    capture = run_once(env, diagnostic=diagnostic)
    report = capture.meta.get(
        "report_only_prefill",
        {
            "status": "INCOMPLETE",
            "label": "REPORT ONLY - UNVERIFIED - NOT GATE EVIDENCE",
            "warmup": [],
            "measured": [],
            "issues": ["decode_wake_incomplete"],
        },
    )
    issues = list(capture.infra)
    if capture.evidence is not None:
        try:
            issues += [
                r for r in _guard_issues(env.contract, capture.evidence, records) if r != "contract_unbound"
            ]
        except (InvalidMeasurement, TypeError, ValueError):
            issues.append("prefill_guards_unreadable")
    else:
        issues.append("prefill_preparation_incomplete")
    report["issues"] += list(dict.fromkeys(issues))
    if report["issues"]:
        report["status"] = "INCOMPLETE"
    return {
        "workload": env.contract.prefill_workload_id,
        "decode_contract_sha256": env.contract.sha256,
        "fake": env.fake,
        "report": report,
        "preparation": capture.meta,
        "preflight": capture.preflight,
        "telemetry": capture.telemetry,
    }


def prefill_files(root):
    """Even an unreadable diagnostic report must not prevent a decode baseline binding."""
    import hashlib

    results = []
    for path in sorted(Path(root).glob("L8-session*/prefill.json")):
        digest = None
        try:
            raw = path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            doc = json.loads(raw)
            if not isinstance(doc, dict) or not isinstance(doc.get("report"), dict):
                raise ValueError("prefill report shape unreadable")
            if not isinstance(doc["report"].get("measured", []), list):
                raise ValueError("prefill requests unreadable")
        except (OSError, ValueError, TypeError) as exc:
            doc = {
                "report": {
                    "status": "INCOMPLETE",
                    "issues": [f"prefill_report_unreadable:{type(exc).__name__}"],
                }
            }
        results.append({"file": path.relative_to(root).as_posix(), "sha256": digest, "doc": doc})
    return results


def prefill_coverage(files, contract_sha256, *, fake):
    """Coverage only; never changes a decode verdict or baseline provenance."""
    coverage = []
    for session in range(1, 6):
        matches = [
            entry for entry in files if re.match(rf"L8-session{session}-[^/]+/prefill.json$", entry["file"])
        ]
        valid = len(matches) == 1 and all(
            entry["doc"].get("fake") is fake
            and entry["doc"].get("decode_contract_sha256") == contract_sha256
            and entry["doc"].get("report", {}).get("status") == "COMPLETE"
            and len(entry["doc"]["report"].get("measured", [])) == 5
            for entry in matches
        )
        coverage.append(
            {
                "session": session,
                "status": "COMPLETE" if valid else "INCOMPLETE",
                "reports": [
                    {
                        "file": entry["file"],
                        "sha256": entry["sha256"],
                        "status": entry["doc"].get("report", {}).get("status", "INCOMPLETE"),
                        "measured_requests": len(entry["doc"].get("report", {}).get("measured", [])),
                        "issues": entry["doc"].get("report", {}).get("issues", []),
                    }
                    for entry in matches
                ],
            }
        )
    return coverage
