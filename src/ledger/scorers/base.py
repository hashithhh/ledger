"""The scorer interface: every score is (value, rationale, low_confidence).

OWNER-REWRITE: owner rewrites this against tests/test_scorer_interface.py (vault item 2.2, 🧑).
This is a draft; the tests are the source of truth. Scorers stay behind this interface because
the P0 G1 verdict may force a scoring redesign (owner override, 2026-09-30).
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Score:
    value: float
    rationale: str
    low_confidence: bool
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        v = self.value
        if isinstance(v, bool) or not isinstance(v, int | float):
            raise TypeError("value must be a number")
        if not math.isfinite(v) or not 0.0 <= v <= 1.0:
            raise ValueError("value must be finite and in [0, 1]")
        object.__setattr__(self, "value", float(v))
        if not isinstance(self.rationale, str):
            raise TypeError("rationale must be a string")
        if not self.rationale.strip():
            raise ValueError("rationale must be non-empty: no bare numbers")
        if not isinstance(self.low_confidence, bool):
            raise TypeError("low_confidence must be a bool")


@dataclass(frozen=True)
class TurnView:
    """What a scorer may read about a turn. Content fields are None for metadata-only projects."""

    turn_id: str
    project_id: int
    content_stored: bool
    input: str | None
    output: str | None
    retrieved_context: list[str] | None
    tool_calls: list[dict] | None
    tool_calls_meta: list[dict]
    tools_declared: list[dict]
    agent_model: str | None
    expected_min_steps: int | None
    metadata: dict


class NotScorable(Exception):
    """This scorer cannot score this turn at all (e.g. content not stored). Not retried."""


class Scorer(ABC):
    name: str  # matches jobs.scorer
    version: str  # recorded on every score; changes when logic, prompt or judge model changes
    needs_content: bool

    @abstractmethod
    def score(self, turn: TurnView) -> Score: ...
