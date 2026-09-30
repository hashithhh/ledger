"""Candidate regression cases: a score below the case threshold proposes a case; a human decides.

- Threshold (ADR-016): LEDGER_CASE_THRESHOLD (default 0.5) with per-scorer overrides
  LEDGER_CASE_THRESHOLDS="groundedness=0.6,task_completion=0.5". A score strictly below it proposes.
- The case snapshots what a reviewer needs (vault 3.2): the turn's input, context, tool calls and output
  (only when the project stores content, ADR-013), the trace position, and the failing score.
- The expected-behaviour draft is the judge's failure rationale; the reviewer must confirm or edit it
  before promotion (ADR-005). One case per (turn, scorer); a re-scored turn never proposes twice.
"""

from __future__ import annotations

from collections.abc import Callable

from psycopg.types.json import Jsonb

from ledger.config import Settings
from ledger.scorers import SCORER_NAMES
from ledger.scorers.base import Score, TurnView


def _valid(value: float, what: str) -> float:
    if not 0.0 < value <= 1.0:
        raise ValueError(f"{what} must be in (0, 1], got {value}")
    return value


def case_thresholds(settings: Settings) -> Callable[[str], float]:
    default = _valid(float(settings.case_threshold), "LEDGER_CASE_THRESHOLD")
    overrides: dict[str, float] = {}
    for item in settings.case_thresholds:
        name, sep, raw = item.partition("=")
        name = name.strip()
        if not sep or name not in SCORER_NAMES:
            known = ", ".join(SCORER_NAMES)
            raise ValueError(
                f"LEDGER_CASE_THRESHOLDS entry {item!r} must be <scorer>=<value>; scorers: {known}"
            )
        overrides[name] = _valid(float(raw), f"threshold for {name}")
    return lambda scorer: overrides.get(scorer, default)


def snapshot(turn: TurnView, trace_id: str, turn_index: int, scorer: str, version: str, score: Score) -> dict:
    snap: dict = {
        "trace_id": trace_id,
        "turn_index": turn_index,
        "content_stored": turn.content_stored,
        "model": turn.agent_model,
        "tools_declared": turn.tools_declared,
        "expected_min_steps": turn.expected_min_steps,
        "metadata": turn.metadata,
        "score": {
            "scorer": scorer,
            "scorer_version": version,
            "value": score.value,
            "rationale": score.rationale,
            "low_confidence": score.low_confidence,
            "details": score.details,
        },
    }
    if turn.content_stored:
        snap.update(input=turn.input, output=turn.output, retrieved_context=turn.retrieved_context,
                    tool_calls=turn.tool_calls)  # fmt: skip
    else:
        snap["tool_calls_meta"] = turn.tool_calls_meta
    return snap


def propose_case(
    conn, turn: TurnView, scorer: str, version: str, score_id: int, score: Score, threshold: float
) -> int | None:
    """Create a pending case if the score is below the threshold. Returns the case id, or None."""
    if score.value >= threshold:
        return None
    trace_id, turn_index = conn.execute(
        "SELECT trace_id, turn_index FROM turns WHERE turn_id = %s", (turn.turn_id,)
    ).fetchone()
    row = conn.execute(
        "INSERT INTO cases (project_id, turn_id, scorer, scorer_version, score_id, score_value, threshold, "
        "snapshot, expected_behaviour_draft) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (turn_id, scorer) DO NOTHING RETURNING id",
        (turn.project_id, turn.turn_id, scorer, version, score_id, score.value, threshold,
         Jsonb(snapshot(turn, trace_id, turn_index, scorer, version, score)), score.rationale),
    ).fetchone()  # fmt: skip
    return row[0] if row else None
