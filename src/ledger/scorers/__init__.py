"""Scorer registry. Four scorers (vault): two LLM-judged, two programmatic."""

from __future__ import annotations

from ledger.scorers.base import Scorer

SCORER_NAMES = ("task_completion", "groundedness", "tool_call_correctness", "path_efficiency")
LLM_SCORERS = frozenset({"task_completion", "groundedness"})
NEEDS_CONTENT = {
    "task_completion": True,
    "groundedness": True,
    "tool_call_correctness": False,
    "path_efficiency": False,
}


def build_scorers(names, judge, *, task_completion_mode="original") -> list[Scorer]:
    """Instantiate the enabled scorers. LLM scorers need a judge client."""
    from ledger.scorers.decomposed import DecomposedTaskCompletionScorer
    from ledger.scorers.llm import GroundednessScorer, TaskCompletionScorer
    from ledger.scorers.programmatic import PathEfficiencyScorer, ToolCallCorrectnessScorer

    if task_completion_mode not in ("original", "decomposed"):
        raise ValueError("LEDGER_TASK_COMPLETION_MODE must be 'original' or 'decomposed'")
    classes = {
        "task_completion": (
            DecomposedTaskCompletionScorer if task_completion_mode == "decomposed" else TaskCompletionScorer
        ),
        "groundedness": GroundednessScorer,
        "tool_call_correctness": ToolCallCorrectnessScorer,
        "path_efficiency": PathEfficiencyScorer,
    }
    built = []
    for name in names:
        if name not in classes:
            raise ValueError(f"unknown scorer {name!r}; known: {', '.join(SCORER_NAMES)}")
        if name in LLM_SCORERS:
            if judge is None:
                raise ValueError(
                    f"scorer {name!r} needs a judge (set LEDGER_JUDGE_BASE_URL / _MODEL / _TEMPERATURE)"
                )
            built.append(classes[name](judge))
        else:
            built.append(classes[name]())
    return built
