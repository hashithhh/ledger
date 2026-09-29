"""LLM scorers reuse the probe's CANONICAL prompts and STRICT parsing, byte for byte.

probe/ is never modified. Parity is checked by running the probe's own render() and
parse_judgement() (extracted from probe/ledger_judge_probe.py with ast, so the probe's
numpy/scipy imports are not needed) against the service's implementations.
"""

import ast
import json
import math
import re

import pytest
from conftest import ROOT
from fake_judge import FakeJudge
from test_scorer_interface import turn_view

from ledger.scorers.judge import JudgeClient, JudgeConfig, JudgeError
from ledger.scorers.llm import PROMPTS_DIR, TaskCompletionScorer, parse_judgement, render

PROBE = ROOT / "probe"


def _probe_namespace():
    src = (PROBE / "ledger_judge_probe.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    keep = {"_is_number", "parse_judgement", "render"}
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in keep]
    nodes += [
        n
        for n in tree.body
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "PLACEHOLDER_RE" for t in n.targets)
    ]
    ns = {"json": json, "math": math, "re": re}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "probe_subset", "exec"), ns)  # noqa: S102 - trusted repo file
    return ns


PROBE_NS = _probe_namespace()


@pytest.mark.parametrize("scorer", ["task_completion", "groundedness"])
def test_canonical_prompt_is_byte_identical_to_the_probe(scorer):
    ours = (PROMPTS_DIR / f"{scorer}.canonical.txt").read_bytes().replace(b"\r\n", b"\n")
    probe = (PROBE / "prompts" / f"{scorer}.canonical.txt").read_bytes().replace(b"\r\n", b"\n")
    assert ours == probe


@pytest.mark.parametrize(
    "turn",
    [
        {"question": "Q?", "answer": "A.", "retrieved_context": ["c1", "c2"], "tool_calls": []},
        {
            "question": "Q?",
            "answer": "A.",
            "retrieved_context": [],
            "tool_calls": [{"name": "s", "arguments": {}}],
        },
        {"question": "Q?", "answer": "A.", "retrieved_context": "one string", "tool_calls": []},
    ],
)
def test_render_matches_the_probe(turn):
    template = (PROMPTS_DIR / "groundedness.canonical.txt").read_text(encoding="utf-8")
    assert render(template, turn) == PROBE_NS["render"](template, turn)


@pytest.mark.parametrize(
    "content",
    [
        '{"score": 0.7, "rationale": "fine", "low_confidence": false}',
        '  {"score": 1, "rationale": "fine", "low_confidence": true}\n',
        '```json\n{"score": 0.7, "rationale": "x", "low_confidence": false}\n```',
        '{"score": "0.7", "rationale": "x", "low_confidence": false}',
        '{"score": 1.2, "rationale": "x", "low_confidence": false}',
        '{"score": true, "rationale": "x", "low_confidence": false}',
        '{"score": NaN, "rationale": "x", "low_confidence": false}',
        '{"score": 0.5, "rationale": "", "low_confidence": false}',
        '{"score": 0.5, "rationale": "x", "low_confidence": "no"}',
        '{"score": 0.5, "rationale": "x", "low_confidence": false, "extra": 1}',
        '{"score": 0.5, "rationale": "x"}',
        "",
        None,
    ],
)
def test_strict_parse_matches_the_probe(content):
    assert parse_judgement(content) == PROBE_NS["parse_judgement"](content)


def _scorer(fake, **cfg):
    config = JudgeConfig(base_url="http://fake/v1", model="fake-judge", temperature=0.3, **cfg)
    return TaskCompletionScorer(JudgeClient(config, transport=fake.transport()))


def test_task_completion_scores_through_the_judge():
    fake = FakeJudge()
    s = _scorer(fake).score(turn_view(output="FAKE_SCORE=0.25 answer"))
    assert (s.value, s.low_confidence) == (0.25, False) and "FAKE rationale" in s.rationale
    body = fake.bodies[0]
    assert body["temperature"] == 0.3 and body["model"] == "fake-judge"
    assert "FAKE question?" in body["messages"][0]["content"]


def test_one_retry_on_parse_failure_then_success():
    fake = FakeJudge()
    fake.garbage_first = 1
    s = _scorer(fake).score(turn_view())
    assert fake.calls == 2 and s.value == 0.9
    assert s.details["parse_attempts"] == 2


def test_two_parse_failures_raise_so_the_job_retries():
    fake = FakeJudge()
    fake.garbage_first = 2
    with pytest.raises(JudgeError, match="parse"):
        _scorer(fake).score(turn_view())


def test_judge_http_error_raises():
    fake = FakeJudge()
    fake.status = 503
    with pytest.raises(JudgeError):
        _scorer(fake).score(turn_view())


def test_version_pins_prompt_and_judge_model():
    s = _scorer(FakeJudge())
    assert "fake-judge" in s.version and re.search(r"prompt-[0-9a-f]{12}", s.version)


def test_extra_body_cannot_override_core_fields():
    with pytest.raises(ValueError):
        JudgeConfig(base_url="http://fake/v1", model="m", temperature=0.3, extra_body={"temperature": 1.0})


def test_truncated_output_is_flagged_in_details():
    fake = FakeJudge()
    fake.finish_reason = "length"
    s = _scorer(fake).score(turn_view())
    assert s.details["finish_reason"] == "length"
