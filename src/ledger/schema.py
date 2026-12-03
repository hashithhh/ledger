"""Ledger trace schema: the JSON a client POSTs to /v1/traces.

OWNER-REWRITE: owner rewrites this against tests/test_trace_schema.py (vault item 1.2, 🧑).
This is a draft; the tests are the source of truth.

DRAFT (Claude, branch draft/owner-fixes, 2026-10-02): bounds and a storability check for findings S1-S4 in
docs/review/c-review-findings.md. The owner reviews, adopts or retypes it.

The project is deliberately absent: it is derived from the API key, never client-supplied.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

MAX_TURNS_PER_TRACE = 200
TRACE_ID_PATTERN = r"^[A-Za-z0-9._:-]{1,200}$"

# Integer bounds (finding S1). turns.turn_index and turns.expected_min_steps are Postgres `integer`
# (int4, migration 0002), so a larger value passed validation and then overflowed inside the write
# transaction (HTTP 500). Bounding them here makes it a 422. MAX_TURN_INDEX is the column limit itself: a
# trace holds at most 200 turns, but their indexes need not be dense, so only storage bounds the index.
# MAX_EXPECTED_MIN_STEPS is a product bound, far below the column limit: a declared shortest path longer
# than 1000 steps is not a usable baseline for path_efficiency.
PG_INT4_MAX = 2_147_483_647
MAX_TURN_INDEX = PG_INT4_MAX
MAX_EXPECTED_MIN_STEPS = 1000


def _string_problem(s: str) -> str | None:
    # U+0000: Postgres text and jsonb cannot store it (finding S2). A lone surrogate is not Unicode text and
    # cannot be encoded as UTF-8, so the fingerprint and the insert would both fail.
    if "\x00" in s:
        return "contains U+0000 (NUL), which cannot be stored"
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        return "contains a lone surrogate, which is not valid Unicode"
    return None


def unstorable_value(value: Any) -> str | None:
    """Describe the first value in `value` that cannot be stored and fingerprinted faithfully, or None.

    One walker over a free-form value: every string and every dict key is checked for U+0000 and lone
    surrogates (S2), every float for NaN / Infinity / -Infinity (S3; JSON has no such numbers, and Python's
    encoder would otherwise turn them into null). Iterative, so deeply nested client JSON cannot exhaust the
    recursion limit. Dict keys appear in the returned path via ascii(), so the message itself is always
    encodable.
    """
    stack: list[tuple[str, Any]] = [("", value)]
    while stack:
        path, v = stack.pop()
        if isinstance(v, str):
            problem = _string_problem(v)
            if problem:
                return f"{path or 'value'}: {problem}"
        elif isinstance(v, float):
            if not math.isfinite(v):
                return f"{path or 'value'}: non-finite number ({v!r}) is not valid JSON"
        elif isinstance(v, dict):
            for key, item in v.items():
                if isinstance(key, str) and (problem := _string_problem(key)):
                    return f"{path or 'value'}: key {ascii(key)} {problem}"
                stack.append((f"{path}[{ascii(key)}]", item))
        elif isinstance(v, list | tuple):
            stack.extend((f"{path}[{i}]", item) for i, item in enumerate(v))
    return None


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolCall(_Strict):
    name: str = Field(min_length=1, max_length=200)
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    error: str | None = None
    # S4: ge=0 alone rejects NaN (NaN >= 0 is false) but lets +Infinity through.
    duration_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class ToolSpec(_Strict):
    """A tool the agent had available, with the JSON schema of its arguments."""

    name: str = Field(min_length=1, max_length=200)
    parameters: dict[str, Any] = Field(default_factory=dict)


class Turn(_Strict):
    turn_index: StrictInt = Field(ge=0, le=MAX_TURN_INDEX)
    input: str | None = None
    output: str | None = None
    retrieved_context: list[str] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tools: list[ToolSpec] = Field(default_factory=list)
    model: str | None = Field(default=None, max_length=200)
    expected_min_steps: StrictInt | None = Field(default=None, ge=1, le=MAX_EXPECTED_MIN_STEPS)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TracePayload(_Strict):
    trace_id: str = Field(pattern=TRACE_ID_PATTERN)
    agent: str | None = Field(default=None, max_length=200)
    metadata: dict[str, Any] = Field(default_factory=dict)
    turns: list[Turn] = Field(min_length=1, max_length=MAX_TURNS_PER_TRACE)

    @model_validator(mode="after")
    def _turn_indexes_unique(self) -> TracePayload:
        idx = [t.turn_index for t in self.turns]
        if len(idx) != len(set(idx)):
            raise ValueError("turn_index values must be unique within a trace")
        return self

    @model_validator(mode="after")
    def _storable(self) -> TracePayload:
        # Every free-form value, in one place: agent, metadata, and per turn input, output, retrieved
        # context, model, metadata, tool-call name/arguments/result/error and tool-spec name/parameters.
        # Walking the whole dump also covers fields added later.
        problem = unstorable_value(self.model_dump())
        if problem:
            raise ValueError(f"unstorable value at {problem}")
        return self

    def canonical_sha256(self, *, legacy_turn_order: bool = False) -> bytes:
        """Hash of the payload's canonical JSON: the idempotency fingerprint for a trace.

        Raises ValueError rather than fingerprint a non-finite number: model_dump(mode="json") would turn NaN
        and Infinity into null, so different payloads would share a fingerprint (S3). Validation already
        rejects them; this covers models built with model_construct() or mutated after validation.
        """
        problem = unstorable_value(self.model_dump())
        if problem:
            raise ValueError(f"cannot fingerprint: unstorable value at {problem}")
        data = self.model_dump(mode="json")
        if not legacy_turn_order:
            data["turns"].sort(key=lambda t: t["turn_index"])
        doc = json.dumps(
            data,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        return hashlib.sha256(doc.encode("utf-8")).digest()
