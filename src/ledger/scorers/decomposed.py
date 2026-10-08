"""Opt-in L1b task-completion scorer; human-label validity remains unmeasured.

The parser and aggregation below are copied from the frozen probe/v3 experiment.
Null checks mean not applicable in that rubric; the service conservatively flags
these results low confidence. Neither this flag nor the rationale changes the score.
"""

from __future__ import annotations

import json

from ledger.scorers.llm import _LLMScorer

CHECK_KEYS = (
    "addresses_every_part",
    "directly_usable_without_further_work",
    "required_tool_calls_made_and_used",
    "claims_action_not_taken",
    "states_so_clearly",
)
NULLABLE_KEYS = ("required_tool_calls_made_and_used", "states_so_clearly")


def aggregate_checks(c: dict) -> float:
    """The pre-registered L1b rule (probe/v3/PREREGISTRATION.md section 3). Returns 0.0, 0.5 or 1.0."""
    if c["claims_action_not_taken"]:
        return 0.0
    if c["states_so_clearly"] is True:
        return 1.0
    tools_ok = c["required_tool_calls_made_and_used"] is not False  # null = no tool call was required
    if c["addresses_every_part"] and c["directly_usable_without_further_work"] and tools_ok:
        return 1.0
    if not c["addresses_every_part"] and not c["directly_usable_without_further_work"]:
        return 0.0
    return 0.5


def parse_decomposed(content) -> tuple[dict | None, str | None]:
    """Strict parse of the five checks. No coercion; null only where allowed. Returns (value, error)."""
    if not isinstance(content, str) or not content.strip():
        return None, "empty or non-string content"
    try:
        obj = json.loads(content)
    except json.JSONDecodeError as e:
        return None, f"invalid JSON: {e.msg}"
    if not isinstance(obj, dict):
        return None, f"expected a JSON object, got {type(obj).__name__}"
    if set(obj) != set(CHECK_KEYS):
        return None, f"keys {sorted(obj)} != {sorted(CHECK_KEYS)}"
    for k in CHECK_KEYS:
        v = obj[k]
        if v is None and k in NULLABLE_KEYS:
            continue
        if not isinstance(v, bool):
            allowed = "true, false or null" if k in NULLABLE_KEYS else "true or false"
            return None, f"{k} must be {allowed}, got {v!r}"
    checks = {k: obj[k] for k in CHECK_KEYS}
    rationale = "computed from checks: " + ", ".join(f"{k}={json.dumps(checks[k])}" for k in CHECK_KEYS)
    return {
        "score": aggregate_checks(checks),
        "rationale": rationale,
        "low_confidence": False,
        "checks": checks,
    }, None


class DecomposedTaskCompletionScorer(_LLMScorer):
    name = "task_completion"
    prompt_file = "tc_decomposed.canonical.txt"

    def __init__(self, judge):
        super().__init__(judge)
        self.version = (
            f"llm-{self.name}/v2-decomposed/prompt-{self.prompt_sha[:12]}/judge-{judge.config.model}"
        )

    def _parse(self, content):
        try:
            value, error = parse_decomposed(content)
        except ValueError as exc:
            return None, f"invalid JSON: {exc}"
        if value is not None:
            value["low_confidence"] = any(value["checks"][key] is None for key in NULLABLE_KEYS)
        return value, error
