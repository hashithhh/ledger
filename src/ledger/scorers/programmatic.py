"""Programmatic scorers: tool-call correctness and path efficiency. Deterministic (run-to-run
sigma = 0 by construction), and they work on metadata-only projects with reduced confidence."""

from __future__ import annotations

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, UnknownType
from referencing import Registry
from referencing.exceptions import Unresolvable

from ledger.scorers.base import Score, Scorer, TurnView
from ledger.toolcalls import call_metadata

# jsonschema error messages quote the offending argument value, so one oversized argument used to be
# copied whole into details["problems"] and the rationale (both stored, copied into case snapshots and
# served by /v1/turns). Bounds (run 7): each quoted message is cut to MAX_MESSAGE_CHARS with an explicit
# marker, and at most MAX_PROBLEMS problems are kept in details (the number omitted is recorded). Worst
# case per score is then about MAX_PROBLEMS x (200-char tool name + 200-char message + ~60 chars) ~= 46 KB,
# far below the 1 MiB details bound, so a turn with huge arguments is scored instead
# of failing. 200 characters keep the start of every message (the schema keyword and the start of the
# value), which is what a reviewer reads.
MAX_MESSAGE_CHARS = 200
MAX_PROBLEMS = 100


def _clip(text: str, limit: int = MAX_MESSAGE_CHARS) -> str:
    return text if len(text) <= limit else f"{text[:limit]}…[truncated {len(text) - limit} chars]"


# Tool schemas come from whoever holds the agent's key. By default jsonschema downloads a remote $ref, so a
# schema could make the worker call an internal address. This registry holds nothing and fetches nothing:
# references inside the schema still work, any other is "unresolvable".
OFFLINE: Registry = Registry()


def _calls(turn: TurnView) -> list[dict]:
    if turn.content_stored and turn.tool_calls is not None:
        return turn.tool_calls
    return turn.tool_calls_meta


class ToolCallCorrectnessScorer(Scorer):
    """Fraction of tool calls that used a declared tool, returned no error and, when arguments are
    stored, passed the declared JSON schema."""

    name = "tool_call_correctness"
    version = "prog-tool_call_correctness/v2"
    needs_content = False

    def score(self, turn: TurnView) -> Score:
        calls = _calls(turn)
        if not calls:
            return Score(1.0, "No tool calls were made, so no call could be wrong.", True, {"n_calls": 0})
        declared = {t["name"]: (t.get("parameters") or {}) for t in turn.tools_declared}
        problems: list[str] = []
        ok = 0
        for i, call in enumerate(calls):
            issues = []
            if declared and call["name"] not in declared:
                issues.append("tool was not declared")
            if call.get("error"):
                issues.append("tool returned an error")
            schema = declared.get(call["name"])
            if schema and turn.content_stored and "arguments" in call:
                validator = Draft202012Validator(schema, registry=OFFLINE)
                try:
                    errors = sorted(validator.iter_errors(call["arguments"]), key=str)
                    if errors:
                        issues.append(f"arguments invalid ({_clip(errors[0].message)})")
                except SchemaError:
                    issues.append("declared schema is itself invalid")
                except (UnknownType, Unresolvable, RecursionError):  # unknown type / $ref / endless $ref
                    issues.append("declared schema cannot be used (unknown type or unresolvable $ref)")
            if issues:
                problems.append(f"call {i} '{call['name']}': {', '.join(issues)}")
            else:
                ok += 1
        notes = []
        if not declared:
            notes.append("No tools were declared, so only tool errors were checked.")
        if not turn.content_stored:
            notes.append("Arguments are not stored (metadata-only project), so schemas were not checked.")
        rationale = f"{ok}/{len(calls)} tool calls were correct."
        if problems:
            rationale += " " + "; ".join(problems[:5]) + ("; …" if len(problems) > 5 else "") + "."
        if notes:
            rationale += " " + " ".join(notes)
        return Score(
            ok / len(calls),
            rationale,
            bool(notes),
            {
                "n_calls": len(calls),
                "n_correct": ok,
                "problems": problems[:MAX_PROBLEMS],
                **(
                    {"problems_omitted": len(problems) - MAX_PROBLEMS} if len(problems) > MAX_PROBLEMS else {}
                ),
            },
        )


def _repeats(calls: list[dict], with_arguments: bool) -> list[bool | None]:
    """For each call: does it repeat an identical earlier one? None = cannot be known (ADR-026)."""
    if not with_arguments:
        # Worked out when the trace arrived. Turns from before that have no such field, and calling the same
        # tool twice is no evidence of a repeat.
        return [call["repeat_of"] is not None if "repeat_of" in call else None for call in calls]
    return [m["repeat_of"] is not None for m in call_metadata(calls)]


class PathEfficiencyScorer(Scorer):
    """Steps taken vs a baseline. With expected_min_steps: min(1, expected / taken). Without one,
    an estimate: calls that were neither repeats of an identical earlier call nor errors, over all
    calls, marked low-confidence (the vault leaves the per-agent baseline question open)."""

    name = "path_efficiency"
    version = "prog-path_efficiency/v2"
    needs_content = False

    def score(self, turn: TurnView) -> Score:
        calls = _calls(turn)
        n = len(calls)
        if turn.expected_min_steps:
            if n == 0:
                return Score(
                    1.0,
                    "No tool calls were made; efficiency cannot be worse than the baseline.",
                    True,
                    {"n_calls": 0},
                )
            value = min(1.0, turn.expected_min_steps / n)
            return Score(
                value,
                f"{n} tool calls against an expected minimum of {turn.expected_min_steps}.",
                False,
                {"n_calls": n, "expected_min_steps": turn.expected_min_steps},
            )
        if n == 0:
            return Score(1.0, "No tool calls were made: the shortest possible path.", True, {"n_calls": 0})
        repeats = _repeats(calls, with_arguments=turn.content_stored)
        wasted = sum(bool(r or call.get("error")) for r, call in zip(repeats, calls, strict=True))
        unknown = any(r is None for r in repeats)
        return Score(
            (n - wasted) / n,
            f"{wasted} of {n} tool calls were repeats of an identical earlier call or errors. "
            "No per-agent baseline (expected_min_steps) was given, so this is an estimate."
            + (" Arguments were not stored, so repeats could not be told apart." if unknown else ""),
            True,
            {"n_calls": n, "wasted": wasted},
        )
