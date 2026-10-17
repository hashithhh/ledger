"""Programmatic performance adapters; no judge, I/O or quality-registry changes.

Score.value encodes the registered predicate, not a clamped speed ratio. Raw
rates/ratios and units are retained in details. Report-only secondary scores
encode availability and never contribute a pass/regression decision.
"""

from __future__ import annotations

import math
from statistics import median

from ledger.config import Settings
from ledger.perf_contract import PerfContract
from ledger.perf_evidence import decode_records
from ledger.perf_gate import (
    NS_PER_SECOND,
    REQUESTS_PER_ATTEMPT,
    _valid_request,
    aggregate_attempt,
    attempt_passes,
)
from ledger.scorers.base import NotScorable, Score, Scorer, TurnView


def _metadata(turn: TurnView) -> dict:
    metadata = turn.metadata.get("performance")
    if not isinstance(metadata, dict):
        raise NotScorable("performance evidence is missing")
    return metadata


class DecodeThroughputScorer(Scorer):
    name = "perf_decode"
    version = "perf-decode-score/v1"
    needs_content = False

    def __init__(self, cold_start_min_samples: int | None = None):
        self.minimum = (
            Settings.cold_start_min_samples if cold_start_min_samples is None else cold_start_min_samples
        )

    def score(self, turn: TurnView) -> Score:
        data = _metadata(turn)
        try:
            contract = PerfContract.from_snapshot(data["contract_snapshot"])
            records = decode_records(data["records"])
            # The accepted core's request check: failed, incomplete, timed-out or
            # misaligned requests are unscorable, never a passing attempt.
            for record in records:
                _valid_request(record, contract.guards.request_timeout_s)
            rate = aggregate_attempt(records)
            passed = attempt_passes(records, contract.baseline_decode_tps)
            ratio = rate / contract.baseline_decode_tps
            if not math.isfinite(ratio):
                raise ValueError("nonfinite ratio")
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise NotScorable("valid decode timings and a frozen positive baseline are required") from exc
        prior = data.get("prior_samples", 0)
        low = (
            data.get("phase") != "steady"
            or any(r.phase != "steady" for r in records)
            or len(records) < REQUESTS_PER_ATTEMPT
            or type(prior) is not int
            or prior < self.minimum
        )
        rationale = (
            f"Decode {rate:g} tokens/s; registered attempt predicate "
            f"R_a >= 0.95 * B ({contract.baseline_decode_tps:g} tokens/s): "
            f"{'pass' if passed else 'fail'}. "
            f"Confidence: {'low (cold or low sample)' if low else 'established'}."
        )
        return Score(
            float(passed),
            rationale,
            low,
            {
                "role": "primary_attempt_predicate",
                "raw_tokens_per_second": rate,
                "raw_ratio": ratio,
                "baseline_tokens_per_second": contract.baseline_decode_tps,
                "unit": "tokens/s",
                "direction": "higher_is_better",
                "request_count": len(records),
                "contract_sha256": contract.sha256,
                "algorithm_version": contract.algorithm_version,
            },
        )


def _finite_time(value: object) -> float | None:
    if type(value) not in (int, float):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def _completed_artifact(row: dict) -> dict | None:
    """The terminal record of a successful Gate 2 `CollectedRequest.artifact()`.

    A failed, errored or unterminated request yields None: its secondary
    timings are unavailable, never a flattering observation.
    """
    terminal = row.get("terminal")
    if row.get("error") is not None or not isinstance(terminal, dict) or terminal.get("done") is not True:
        return None
    return terminal


class _ReportOnly(Scorer):
    needs_content = False

    def __init__(self, cold_start_min_samples: int | None = None):
        self.minimum = (
            Settings.cold_start_min_samples if cold_start_min_samples is None else cold_start_min_samples
        )

    def seconds(self, row: dict) -> float | None:
        raise NotImplementedError

    def score(self, turn: TurnView) -> Score:
        data = _metadata(turn)
        rows = data.get("request_records", [])
        values = []
        for row in rows if isinstance(rows, list | tuple) else []:
            if not isinstance(row, dict):
                continue
            # Cold/idle/warm-up observations remain in raw evidence, outside this steady summary.
            if row.get("phase", data.get("phase")) != "steady":
                continue
            value = self.seconds(row)
            if value is not None and value >= 0:
                values.append(value)
        available = bool(values)
        prior = data.get("prior_samples", 0)
        low = (
            not available
            or len(values) < REQUESTS_PER_ATTEMPT
            or data.get("phase") != "steady"
            or type(prior) is not int
            or prior < self.minimum
        )
        return Score(
            float(available),
            f"{self.name}: report-only; "
            f"{len(values)} steady observations; no latency threshold. "
            f"Confidence: {'low' if low else 'established'}.",
            low,
            {
                "role": "report_only",
                "available": available,
                "sample_count": len(values),
                "median_seconds": median(values) if available else None,
                "unit": "seconds",
            },
        )


class FirstChunkScorer(_ReportOnly):
    """Client time to the first complete NDJSON object: a chunk, not a token latency."""

    name = "perf_first_chunk"
    version = "perf-first-chunk-report/v1"

    def seconds(self, row: dict) -> float | None:
        if "first_chunk_at" not in row:  # Pre-computed seconds, same definition.
            return _finite_time(row.get("first_chunk_seconds"))
        if _completed_artifact(row) is None:
            return None
        started, first, ended = (
            _finite_time(row.get(k)) for k in ("started_at", "first_chunk_at", "ended_at")
        )
        if started is None or first is None or ended is None or not started <= first <= ended:
            return None
        return first - started


class PromptEvalScorer(_ReportOnly):
    """Server prompt_eval_duration (integer nanoseconds) in seconds."""

    name = "perf_prompt_eval"
    version = "perf-prompt-eval-report/v1"

    def seconds(self, row: dict) -> float | None:
        if "terminal" in row:
            terminal = _completed_artifact(row)
            value = None if terminal is None else terminal.get("prompt_eval_duration")
        else:
            value = row.get("prompt_eval_duration")
        if type(value) is not int or value <= 0:
            return None
        try:
            return value / NS_PER_SECOND
        except OverflowError:
            return None
