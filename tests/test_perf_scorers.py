"""Programmatic performance scorer CORRECTNESS ONLY, never measurement evidence."""

from dataclasses import replace

import pytest
from perf_support import perf_payload

from ledger.perf_contract import PerfContract
from ledger.perf_evidence import evidence_from_document
from ledger.scorers.base import NotScorable, Score, TurnView
from ledger.scorers.performance import DecodeThroughputScorer, FirstChunkScorer, PromptEvalScorer


def view(*, rate=100, phase="steady", count=12, prior=30):
    payload = perf_payload(rates=(rate, rate, rate))
    records = payload["evidence"]["attempts"][0][:count]
    return TurnView(
        "synthetic",
        1,
        False,
        None,
        None,
        None,
        None,
        [],
        [],
        None,
        None,
        {
            "performance": {
                "contract_snapshot": payload["contract_snapshot"],
                "records": records,
                "phase": phase,
                "prior_samples": prior,
                "request_records": [],
            }
        },
    )


@pytest.mark.parametrize("rate,passed", [(95, True), (94, False), (150, True)])
def test_decode_scorer_uses_registered_boundary_and_preserves_unclamped_ratio(rate, passed):
    result = DecodeThroughputScorer().score(view(rate=rate))
    assert isinstance(result, Score) and result.value == float(passed) and result.rationale
    assert not result.low_confidence
    assert result.details["raw_ratio"] == rate / 100
    assert result.details["raw_tokens_per_second"] == rate


@pytest.mark.parametrize("changes", [{"phase": "cold"}, {"count": 1}, {"prior": 0}])
def test_cold_or_low_sample_scores_are_visibly_low_confidence(changes):
    result = DecodeThroughputScorer().score(view(**changes))
    assert result.low_confidence and "confidence" in result.rationale.lower()


def test_missing_or_invalid_decode_is_unscorable_never_a_regression_score():
    turn = view()
    turn.metadata["performance"]["records"][0]["eval_count"] = 0
    with pytest.raises(NotScorable):
        DecodeThroughputScorer().score(turn)
    with pytest.raises(NotScorable):
        DecodeThroughputScorer().score(replace(turn, metadata={}))


@pytest.mark.parametrize(
    "cls,key,value",
    [(FirstChunkScorer, "first_chunk_seconds", 0.2), (PromptEvalScorer, "prompt_eval_duration", 30_000_000)],
)
def test_secondary_metrics_are_report_only_and_never_invent_a_latency_threshold(cls, key, value):
    turn = view()
    turn.metadata["performance"]["request_records"] = [{key: value}]
    result = cls().score(turn)
    assert result.details["role"] == "report_only" and "report-only" in result.rationale.lower()
    assert result.low_confidence  # One synthetic observation.
    assert result.details["available"]


def test_missing_secondary_data_is_unavailable_without_invalidating_decode():
    for scorer in (PromptEvalScorer(), FirstChunkScorer()):
        result = scorer.score(view())
        assert result.low_confidence and not result.details["available"]
    assert DecodeThroughputScorer().score(view()).value == 1


def test_evidence_roundtrip_preserves_integer_units_and_rejects_unknown_structure():
    payload = perf_payload()
    evidence = evidence_from_document(payload["evidence"])
    assert evidence.attempts[0][0].eval_duration_ns == 2_000_000_000
    assert PerfContract.from_snapshot(payload["contract_snapshot"]).sha256 == evidence.contract_sha256
    with pytest.raises(ValueError):
        evidence_from_document({**payload["evidence"], "unregistered": 1})


def test_secondary_scorers_read_gate2_collector_artifacts_without_renaming_fields():
    turn = view()
    turn.metadata["performance"]["request_records"] = [
        {
            "kind": "generate",
            "clock": "perf_counter",
            "phase": "steady",
            "started_at": 10.0,
            "first_chunk_at": 10.25,
            "ended_at": 12.0,
            "error": None,
            "terminal": {"done": True, "prompt_eval_duration": 30_000_000},
        },
        {
            "phase": "cold",
            "started_at": 20.0,
            "first_chunk_at": 100.0,
            "terminal": {"prompt_eval_duration": 80_000_000_000},
        },
    ]
    first = FirstChunkScorer().score(turn)
    prompt = PromptEvalScorer().score(turn)
    assert first.details["median_seconds"] == 0.25 and first.details["sample_count"] == 1
    assert prompt.details["median_seconds"] == 0.03 and prompt.details["sample_count"] == 1


def test_failed_or_inconsistent_collector_artifacts_are_unavailable_not_observations():
    turn = view()
    base = {
        "phase": "steady",
        "started_at": 10.0,
        "first_chunk_at": 10.25,
        "ended_at": 12.0,
        "error": None,
        "terminal": {"done": True, "prompt_eval_duration": 30_000_000},
    }
    turn.metadata["performance"]["request_records"] = [
        {**base, "error": "request_timeout"},
        {**base, "terminal": {"done": False, "prompt_eval_duration": 30_000_000}},
        {**base, "terminal": None},
        {**base, "first_chunk_at": 9.0, "terminal": {"done": True, "prompt_eval_duration": 0}},
    ]
    for scorer in (FirstChunkScorer(), PromptEvalScorer()):
        result = scorer.score(turn)
        assert result.details["sample_count"] == 0 and not result.details["available"]


def test_failed_requests_cannot_supply_a_passing_attempt_score():
    turn = view()
    turn.metadata["performance"]["records"][0]["done"] = False
    with pytest.raises(NotScorable):
        DecodeThroughputScorer().score(turn)
