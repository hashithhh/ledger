"""Trace identity: turn_id = hash(project, trace_id, turn_index).

OWNER-REWRITE: owner rewrites this against tests/test_identity.py (vault item 1.2, 🧑).
This is a draft so the rest of the system can run; the tests are the source of truth.

Ingest is idempotent on this id, which is what makes at-least-once delivery safe and the
L7 crash test meaningful. The golden vector in the tests freezes it.
"""

from __future__ import annotations

import hashlib

_DOMAIN = b"ledger/turn_id/v1"


def _field(data: bytes) -> bytes:
    # Length-prefixing makes the encoding unambiguous: no separator can shift between fields.
    return len(data).to_bytes(8, "big") + data


def turn_id(project: str, trace_id: str, turn_index: int) -> str:
    for name, value in (("project", project), ("trace_id", trace_id)):
        if not isinstance(value, str):
            raise TypeError(f"{name} must be a str")
        if not value:
            raise ValueError(f"{name} must be non-empty")
    if isinstance(turn_index, bool) or not isinstance(turn_index, int):
        raise TypeError("turn_index must be an int")
    if turn_index < 0:
        raise ValueError("turn_index must be >= 0")
    h = hashlib.sha256(_DOMAIN)
    for part in (project.encode("utf-8"), trace_id.encode("utf-8"), str(turn_index).encode("ascii")):
        h.update(_field(part))
    return h.hexdigest()
