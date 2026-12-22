"""What Ledger keeps about a turn's tool calls whatever the content policy is (ADR-013, ADR-026)."""

from __future__ import annotations

import json


def call_metadata(calls: list[dict]) -> list[dict]:
    """Per call: the tool's name, whether it failed, how long it took, and which earlier call it repeats.

    `repeat_of` is the index of the first earlier call with the same tool and the same arguments, or None.
    It is worked out here, while the arguments are at hand, because a metadata-only project never stores
    them. It says that two calls were equal and nothing about what was in them.
    """
    first: dict[tuple[str, str], int] = {}
    out = []
    for i, call in enumerate(calls):
        key = (call["name"], json.dumps(call.get("arguments"), sort_keys=True, default=str))
        earlier = first.setdefault(key, i)
        out.append(
            {
                "name": call["name"],
                "error": call.get("error") is not None,
                "duration_ms": call.get("duration_ms"),
                "repeat_of": earlier if earlier != i else None,
            }
        )
    return out
