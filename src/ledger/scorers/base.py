"""The scorer interface: every score is (value, rationale, low_confidence).

OWNER-REWRITE: owner rewrites this against tests/test_scorer_interface.py (vault item 2.2, 🧑).
This is a draft; the tests are the source of truth. Scorers stay behind this interface because
the P0 G1 verdict may force a scoring redesign (owner override, 2026-09-30).

DRAFT (Claude, branch draft/owner-fixes, 2026-10-04, run 6 Task 2): findings F1-F3 from run 5 Task 4
(BUILD_STATE.md), implemented as the policy the owner endorsed in principle. The owner reviews, adopts or
retypes it:
- F1: -0.0 is normalised to +0.0.
- F2: an int outside [0, 1] raises ValueError before any float conversion (a huge int used to escape as
  OverflowError from math.isfinite); bool stays a TypeError.
- F3: `details` is validated at construction.
- Run 7: the rationale gets the same NUL / lone-surrogate check; details are deep-copied at construction.
Every ValueError raised by Score is an InvalidScore, which is a ValueError AND a NotScorable: the worker
dead-letters the job after one scorer call instead of retrying a deterministic failure (worker.py's existing
NotScorable branch; queue.py and worker.py are unchanged). TypeErrors stay plain TypeError (the frozen
test_low_confidence_must_be_bool requires TypeError), so a wrongly-typed Score is still retried.
"""

from __future__ import annotations

import copy
import json
import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

# F3 bounds on `details`. Details are diagnostics, not content: the current scorers write a handful of
# counters, the judge's metadata or a list of per-call problems (well under 1 KB on every turn in the test
# suite). They are copied into case snapshots (cases.py) and served by GET /v1/turns, so an unbounded value
# multiplies into storage and API responses. 1 MiB of compact UTF-8 JSON is about 1000x what any current
# scorer writes, and about a fifth of the ingest body limit (5,000,000 bytes), so a scorer cannot store
# much more than a client could send. The depth bound keeps json.dumps (recursive in Python) and Postgres's
# jsonb parser (recursive, stack-limited) far from their limits; current details nest at most 3 levels.
MAX_DETAILS_BYTES = 1_048_576
MAX_DETAILS_DEPTH = 32


class NotScorable(Exception):
    """This scorer cannot score this turn at all (e.g. content not stored). Not retried."""


class InvalidScore(NotScorable, ValueError):
    """A Score that cannot exist (value out of range, blank rationale, unstorable details). Deterministic for
    the same scorer and turn, so it is a NotScorable (the worker dead-letters it at once, reason kept) as well
    as the ValueError callers already catch."""


def _string_problem(s: str) -> str | None:
    # Same rule as schema.py's ingest check: Postgres jsonb cannot hold U+0000, and a lone surrogate is not
    # Unicode text (it cannot be encoded as UTF-8, and jsonb refuses its escape).
    if "\x00" in s:
        return "contains U+0000 (NUL), which cannot be stored"
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        return "contains a lone surrogate, which is not valid Unicode"
    return None


def details_problem(details: Any) -> str | None:
    """Describe why `details` cannot be stored faithfully as a jsonb object, or None if it can.

    Iterative walk first (no recursion, depth-bounded, so a cycle or a very deep value ends with a message
    instead of RecursionError), then the real encoding with allow_nan=False for the size bound. Only str
    keys are accepted: json.dumps would silently turn 1, 1.0 or True into "1", "1.0", "true", and two keys
    could then collide.
    """
    if not isinstance(details, dict):
        return f"details must be a dict, got {type(details).__name__}"
    stack: list[tuple[str, Any, int]] = [("details", details, 1)]
    nodes = 0
    while stack:
        path, v, depth = stack.pop()
        nodes += 1
        if nodes > MAX_DETAILS_BYTES:  # every JSON value takes at least one byte
            return f"details has more than {MAX_DETAILS_BYTES} values, so it is over the size bound"
        if v is None or isinstance(v, bool | int):
            continue
        if isinstance(v, float):
            if not math.isfinite(v):
                return f"{path}: non-finite number ({v!r}) is not valid JSON"
        elif isinstance(v, str):
            if problem := _string_problem(v):
                return f"{path}: {problem}"
        elif isinstance(v, dict | list | tuple):
            if depth > MAX_DETAILS_DEPTH:
                return f"{path}: nested deeper than {MAX_DETAILS_DEPTH} levels (or a cycle)"
            if isinstance(v, dict):
                for key, item in v.items():
                    if not isinstance(key, str):
                        return f"{path}: key of type {type(key).__name__} is not a string"
                    if problem := _string_problem(key):
                        return f"{path}: key {ascii(key)} {problem}"
                    stack.append((f"{path}[{ascii(key)}]", item, depth + 1))
            else:
                stack.extend((f"{path}[{i}]", item, depth + 1) for i, item in enumerate(v))
        else:
            return f"{path}: {type(v).__name__} is not a JSON value"
    try:
        encoded = json.dumps(details, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError) as exc:  # e.g. an int over Python's 4300-digit limit
        return f"details is not JSON-serialisable ({type(exc).__name__}: {exc})"
    size = len(encoded.encode("utf-8"))
    if size > MAX_DETAILS_BYTES:
        return f"details serialises to {size} bytes, over the {MAX_DETAILS_BYTES}-byte bound"
    return None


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
        if isinstance(v, int):
            # F2: compare the int itself; float(10**400) and math.isfinite(10**400) raise OverflowError.
            if not 0 <= v <= 1:
                raise InvalidScore("value must be finite and in [0, 1]")
        elif not math.isfinite(v) or not 0.0 <= v <= 1.0:
            raise InvalidScore("value must be finite and in [0, 1]")
        v = float(v)
        if v == 0.0:
            v = 0.0  # F1: -0.0 == 0.0, so this normalises the sign; a stored or served "-0" is noise
        object.__setattr__(self, "value", v)
        if not isinstance(self.rationale, str):
            raise TypeError("rationale must be a string")
        if not self.rationale.strip():
            raise InvalidScore("rationale must be non-empty: no bare numbers")
        if problem := _string_problem(self.rationale):
            # Run 7: the same storability rule as details (Postgres text cannot hold U+0000). Judge replies
            # are checked in llm.py before Score is built, so a judge's bad rationale stays retryable.
            raise InvalidScore(f"rationale {problem}")
        if not isinstance(self.low_confidence, bool):
            raise TypeError("low_confidence must be a bool")
        if problem := details_problem(self.details):
            raise InvalidScore(problem)
        # Run 7: keep a private copy, so mutating the caller's dict afterwards cannot change a validated Score
        # (a frozen dataclass still holds a mutable dict). Validation bounded depth, so the copy terminates.
        object.__setattr__(self, "details", copy.deepcopy(self.details))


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


class Scorer(ABC):
    name: str  # matches jobs.scorer
    version: str  # recorded on every score; changes when logic, prompt or judge model changes
    needs_content: bool

    @abstractmethod
    def score(self, turn: TurnView) -> Score: ...
