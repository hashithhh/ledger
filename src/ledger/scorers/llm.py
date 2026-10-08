"""LLM-judged scorers: task completion and groundedness.

They use the P0 probe's CANONICAL prompts (byte-identical copies in ./prompts) and the probe's
STRICT parsing: no fence stripping, no coercion, one retry on a parse failure, then the job
fails and the queue retries it. render() and parse_judgement() are verbatim copies of the probe's
functions; tests/test_llm_scorers.py checks prompt bytes and function parity against probe/.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from ledger.scorers.base import NotScorable, Score, Scorer, TurnView, details_problem
from ledger.scorers.judge import JudgeClient, JudgeError

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
PLACEHOLDER_RE = re.compile(r"\{\{([A-Z_]+)\}\}")


# ---- verbatim from probe/ledger_judge_probe.py (parity-tested) --------------------------------
def _is_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)  # noqa: UP038


def parse_judgement(content) -> tuple[dict | None, str | None]:
    """Strict parse. No fence stripping, no coercion. Returns (value, error)."""
    if not isinstance(content, str) or not content.strip():
        return None, "empty or non-string content"
    try:
        obj = json.loads(content)
    except json.JSONDecodeError as e:
        return None, f"invalid JSON: {e.msg}"
    if not isinstance(obj, dict):
        return None, f"expected a JSON object, got {type(obj).__name__}"
    expected = {"score", "rationale", "low_confidence"}
    if set(obj) != expected:
        return None, f"keys {sorted(obj)} != {sorted(expected)}"
    score = obj["score"]
    if not _is_number(score) or not 0 <= score <= 1:
        return None, f"score must be a number in [0, 1], got {score!r}"
    if not isinstance(obj["rationale"], str) or not obj["rationale"].strip():
        return None, "rationale must be a non-empty string"
    if not isinstance(obj["low_confidence"], bool):
        return None, f"low_confidence must be a boolean, got {obj['low_confidence']!r}"
    return {
        "score": float(score),
        "rationale": obj["rationale"],
        "low_confidence": obj["low_confidence"],
    }, None


def render(template: str, turn: dict) -> str:
    ctx = turn["retrieved_context"]
    if isinstance(ctx, list):
        ctx = "\n\n".join(f"[{i}] {c}" for i, c in enumerate(ctx, 1)) or "(no context retrieved)"
    calls = (
        json.dumps(turn["tool_calls"], indent=2, ensure_ascii=False)
        if turn["tool_calls"]
        else "(no tool calls)"
    )
    values = {
        "QUESTION": turn["question"],
        "RETRIEVED_CONTEXT": ctx,
        "ANSWER": turn["answer"],
        "TOOL_CALLS": calls,
    }
    return PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], template)


# ---- end verbatim ------------------------------------------------------------------------------


def parse_reply(content) -> tuple[dict | None, str | None]:
    """parse_judgement (the verbatim probe copy above) plus the one malformed reply it lets escape: json.loads
    raises a plain ValueError, not JSONDecodeError, for an integer longer than Python's 4300-digit limit.
    That is recorded as a parse failure like any other: the same-prompt retry, then JudgeError."""
    try:
        return parse_judgement(content)
    except ValueError as e:
        return None, f"invalid JSON: {e}"


class _LLMScorer(Scorer):
    needs_content = True
    prompt_file: str

    def __init__(self, judge: JudgeClient):
        self._judge = judge
        self._template = (PROMPTS_DIR / self.prompt_file).read_text(encoding="utf-8")
        sha = hashlib.sha256(self._template.replace("\r\n", "\n").encode("utf-8")).hexdigest()
        self.prompt_sha = sha
        self.version = f"llm-{self.name}/v1/prompt-{sha[:12]}/judge-{judge.config.model}"

    def _parse(self, content):
        return parse_reply(content)

    def score(self, turn: TurnView) -> Score:
        if not turn.content_stored:
            raise NotScorable(f"{self.name} needs content; this project stores metadata only")
        prompt = render(
            self._template,
            {
                "question": turn.input or "",
                "answer": turn.output or "",
                "retrieved_context": turn.retrieved_context or [],
                "tool_calls": turn.tool_calls or [],
            },
        )
        last_error = None
        for attempt in (1, 2):  # one retry on a parse failure, same prompt (as in the probe)
            reply = self._judge.complete(prompt)
            value, last_error = self._parse(reply.content)
            # DRAFT (Claude, draft/owner-fixes, run 7): judge-origin problems are checked here, BEFORE
            # Score is built, so they stay retryable. Score raises InvalidScore (a NotScorable: dead after one
            # call) for anything invalid, which is right for a deterministic programmatic scorer but wrong for
            # a judge that may answer well next time. An unstorable rationale is a parse failure (same-prompt
            # retry); unstorable reply metadata is a JudgeError (the queue retries the job up to its cap).
            if value is not None and (problem := details_problem({"rationale": value["rationale"]})):
                value, last_error = None, f"rationale cannot be stored ({problem})"
            if value is not None:
                details = {
                    "judge_model": self._judge.config.model,
                    "model_reported": reply.model_reported,
                    "prompt_sha256": self.prompt_sha,
                    "temperature": self._judge.config.temperature,
                    "finish_reason": reply.finish_reason,
                    "usage": reply.usage,
                    "latency_s": reply.latency_s,
                    "parse_attempts": attempt,
                }
                if "checks" in value:
                    details["checks"] = value["checks"]
                if problem := details_problem(details):
                    raise JudgeError(f"judge reply cannot be stored: {problem}")
                return Score(value["score"], value["rationale"], value["low_confidence"], details=details)
        raise JudgeError(f"judge output failed strict parse twice: {last_error}")


class TaskCompletionScorer(_LLMScorer):
    name = "task_completion"
    prompt_file = "task_completion.canonical.txt"


class GroundednessScorer(_LLMScorer):
    name = "groundedness"
    prompt_file = "groundedness.canonical.txt"
