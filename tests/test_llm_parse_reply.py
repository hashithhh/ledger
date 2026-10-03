"""A judge reply holding an integer over Python's 4300-digit limit is a recorded parse failure, not a raw
ValueError (run 7 Task 3). parse_judgement itself stays a verbatim copy of the probe's (parity-tested)."""

import json

import httpx
import pytest

from ledger.scorers.base import TurnView
from ledger.scorers.judge import JudgeClient, JudgeConfig, JudgeError
from ledger.scorers.llm import TaskCompletionScorer, parse_judgement, parse_reply

BIG = "1" + "0" * 5000
BAD = '{"score": ' + BIG + ', "rationale": "FAKE", "low_confidence": false}'
GOOD = '{"score": 0.75, "rationale": "FAKE ok", "low_confidence": false}'


def test_parse_judgement_still_lets_the_huge_int_escape_and_parse_reply_records_it():
    with pytest.raises(ValueError, match="4300"):
        parse_judgement(BAD)  # the probe's behaviour, kept verbatim
    value, error = parse_reply(BAD)
    assert value is None and error.startswith("invalid JSON: Exceeds the limit (4300 digits)")
    assert parse_reply(GOOD) == parse_judgement(GOOD)


def _scorer(contents):
    calls = []

    def handler(request):
        content = contents[min(len(calls), len(contents) - 1)]
        calls.append(1)
        choice = {"message": {"content": content}, "finish_reason": "stop"}
        body = {"choices": [choice], "model": "fake-judge"}
        return httpx.Response(200, content=json.dumps(body).encode())

    config = JudgeConfig(base_url="http://fake/v1", model="fake-judge", temperature=0.3)
    return TaskCompletionScorer(JudgeClient(config, transport=httpx.MockTransport(handler))), calls


def _turn():
    return TurnView(turn_id="t" * 64, project_id=1, content_stored=True, input="FAKE q", output="FAKE a",
                    retrieved_context=[], tool_calls=[], tool_calls_meta=[], tools_declared=[],
                    agent_model=None, expected_min_steps=None, metadata={})  # fmt: skip


def test_huge_int_once_then_valid_is_the_same_prompt_retry():
    scorer, calls = _scorer([BAD, GOOD])
    s = scorer.score(_turn())
    assert (s.value, s.details["parse_attempts"], len(calls)) == (0.75, 2, 2)


def test_huge_int_twice_is_a_judge_error_naming_the_parse_failure():
    scorer, calls = _scorer([BAD])
    with pytest.raises(JudgeError, match="failed strict parse twice: invalid JSON: Exceeds the limit"):
        scorer.score(_turn())
    assert len(calls) == 2
