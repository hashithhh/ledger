"""Ledger trace schema: the JSON a client POSTs to /v1/traces.

OWNER-REWRITE: owner rewrites this against tests/test_trace_schema.py (vault item 1.2, 🧑).
This is a draft; the tests are the source of truth.

The project is deliberately absent: it is derived from the API key, never client-supplied.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

MAX_TURNS_PER_TRACE = 200
TRACE_ID_PATTERN = r"^[A-Za-z0-9._:-]{1,200}$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolCall(_Strict):
    name: str = Field(min_length=1, max_length=200)
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    error: str | None = None
    duration_ms: float | None = Field(default=None, ge=0)


class ToolSpec(_Strict):
    """A tool the agent had available, with the JSON schema of its arguments."""

    name: str = Field(min_length=1, max_length=200)
    parameters: dict[str, Any] = Field(default_factory=dict)


class Turn(_Strict):
    turn_index: StrictInt = Field(ge=0)
    input: str | None = None
    output: str | None = None
    retrieved_context: list[str] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tools: list[ToolSpec] = Field(default_factory=list)
    model: str | None = Field(default=None, max_length=200)
    expected_min_steps: StrictInt | None = Field(default=None, ge=1)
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

    def canonical_sha256(self) -> bytes:
        """Hash of the payload's canonical JSON: the idempotency fingerprint for a trace."""
        doc = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return hashlib.sha256(doc.encode("utf-8")).digest()
