"""Wires scorers into the worker: load the turn, score it (outside any transaction), and return a
persist step that writes the score idempotently inside the job-completing transaction."""

from __future__ import annotations

import logging

import httpx
from psycopg.types.json import Jsonb

from ledger.cases import case_thresholds, propose_case
from ledger.config import Settings
from ledger.queue import Job
from ledger.scorers import build_scorers
from ledger.scorers.base import NotScorable, Score, TurnView
from ledger.scorers.judge import JudgeClient, JudgeConfig

log = logging.getLogger("ledger.scoring")

TURN_SQL = (
    "SELECT turn_id, project_id, content_stored, input, output, retrieved_context, tool_calls, "
    "tool_calls_meta, tools_declared, agent_model, expected_min_steps, metadata FROM turns WHERE turn_id = %s"
)


def load_turn(conn, turn_id: str) -> TurnView:
    row = conn.execute(TURN_SQL, (turn_id,)).fetchone()
    if row is None:
        raise NotScorable(f"turn {turn_id} no longer exists")
    return TurnView(*row)


def apply_cold_start(conn, project_id: int, scorer: str, s: Score, min_samples: int) -> Score:
    """Cold-start guard (ADR-015): until a project has `min_samples` scores from this scorer, a new
    score is marked low_confidence and says so. The value and the scorer's own details are kept."""
    if s.low_confidence or min_samples <= 0:
        return s
    # Counting stops at min_samples: past it the answer cannot change, and an unbounded count reads
    # every earlier score of the project on every job (ADR-023).
    prior = conn.execute(
        "SELECT count(*) FROM (SELECT 1 FROM scores s JOIN turns t ON t.turn_id = s.turn_id "
        "WHERE t.project_id = %s AND s.scorer = %s LIMIT %s) AS enough",
        (project_id, scorer, min_samples),
    ).fetchone()[0]
    if prior >= min_samples:
        return s
    note = (
        f" Cold start: this project has {prior} earlier {scorer} scores (fewer than {min_samples}), "
        "so treat this score as low confidence."
    )
    details = {**s.details, "cold_start": {"prior_scores": prior, "min_samples": min_samples}}
    return Score(s.value, s.rationale.rstrip() + note, True, details)


def write_score(conn, turn_id: str, scorer: str, version: str, s: Score) -> int | None:
    """Idempotent on (turn, scorer, scorer_version). Returns the new score id, or None if it existed."""
    row = conn.execute(
        "INSERT INTO scores (turn_id, scorer, scorer_version, value, rationale, low_confidence, details) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (turn_id, scorer, scorer_version) DO NOTHING "
        "RETURNING id",
        (turn_id, scorer, version, s.value, s.rationale, s.low_confidence, Jsonb(s.details)),
    ).fetchone()
    return row[0] if row else None


def build_handler(settings: Settings, judge_transport: httpx.BaseTransport | None = None):
    config = JudgeConfig.from_settings(settings)
    judge = JudgeClient(config, transport=judge_transport) if config else None
    if (
        config
        and settings.agent_model
        and config.model.strip().lower() == settings.agent_model.strip().lower()
    ):
        log.warning(
            "SELF-PREFERENCE RISK: judge model %s equals the agent model; "
            "judges tend to favour their own outputs",
            config.model,
        )
    scorers = {
        s.name: s
        for s in build_scorers(settings.scorers, judge, task_completion_mode=settings.task_completion_mode)
    }
    threshold = case_thresholds(settings)  # validated at start, not per job
    if settings.dedup not in ("structural", "off"):
        raise ValueError(f"LEDGER_DEDUP must be 'structural' or 'off', got {settings.dedup!r}")

    def handler(conn, job: Job):
        scorer = scorers.get(job.scorer)
        if scorer is None:
            raise NotScorable(f"scorer {job.scorer!r} is not enabled on this worker")
        turn = load_turn(conn, job.turn_id)
        if scorer.needs_content and not turn.content_stored:
            raise NotScorable(f"{scorer.name} needs content; the project stores metadata only")
        # The run snapshot, not client metadata, is authoritative for the required version.
        if "ledger_eval_run" in (turn.metadata or {}):
            expected = conn.execute(
                "SELECT c.scorer_version FROM eval_run_attempts a "
                "JOIN eval_run_cases c ON c.run_id = a.run_id AND c.case_id = a.case_id "
                "WHERE a.turn_id = %s AND c.scorer = %s",
                (job.turn_id, job.scorer),
            ).fetchone()
            if expected is not None and expected[0] != scorer.version:
                raise NotScorable(
                    f"scorer version mismatch: case requires {expected[0]!r}; "
                    f"worker provides {scorer.version!r}"
                )
        result = scorer.score(turn)  # slow (judge call): outside any transaction
        min_samples = settings.cold_start_min_samples

        def persist(c) -> None:
            guarded = apply_cold_start(c, turn.project_id, scorer.name, result, min_samples)
            score_id = write_score(c, job.turn_id, scorer.name, scorer.version, guarded)
            eval_turn = "ledger_eval_run" in (turn.metadata or {})  # gate re-runs never propose cases
            if score_id is not None and not eval_turn:  # a replayed job never proposes a second case
                propose_case(
                    c,
                    turn,
                    scorer.name,
                    scorer.version,
                    score_id,
                    guarded,
                    threshold(scorer.name),
                    settings.dedup,
                )

        return persist

    return handler
