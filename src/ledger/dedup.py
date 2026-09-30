"""Structural-signature dedup (vault 3.3): failing scorer + tool-call sequence + normalised error.

The signature ignores wording and arguments on purpose: the same bug hit on two different questions
should fold into one case. It cannot tell apart two different bugs that fail the same scorer with the
same tool trace (measured by L4; the embedding challenger is the vault's answer to that).

    parts = {"scorer": ..., "tools": ["search x3+", "refund"], "errors": ["timeout after <n>s", ...]}
    signature = "structural-v1:" + sha256(canonical json of parts)[:16]

Repeat runs of one tool are bucketed (1, x2, x3+) so loop length does not split a loop bug.
Errors are tool-call error texts (metadata-only turns only have an error flag: "error") plus the
scorer's recorded `details.problems`, lower-cased with quoted values and numbers replaced.
"""

from __future__ import annotations

import hashlib
import json
import re

VERSION = "structural-v1"
ACTOR = f"dedup:{VERSION}"  # key labels cannot contain ':' so no API key can pose as this actor

_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_SPACE = re.compile(r"\s+")


def normalise(message: str) -> str:
    text = _QUOTED.sub("<s>", message.lower())
    text = _NUMBER.sub("<n>", text)
    return _SPACE.sub(" ", text).strip()


def _bucketed(names: list[str]) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(names):
        j = i
        while j < len(names) and names[j] == names[i]:
            j += 1
        run = j - i
        out.append(names[i] if run == 1 else f"{names[i]} x2" if run == 2 else f"{names[i]} x3+")
        i = j
    return out


def signature_parts(snapshot: dict) -> dict:
    calls = snapshot.get("tool_calls") or snapshot.get("tool_calls_meta") or []
    errors = set()
    for call in calls:
        err = call.get("error")
        if isinstance(err, str) and err.strip():
            errors.add(normalise(err))
        elif err is True:
            errors.add("error")
    score = snapshot.get("score") or {}
    for problem in (score.get("details") or {}).get("problems") or []:
        errors.add(normalise(str(problem)))
    return {
        "scorer": score.get("scorer"),
        "tools": _bucketed([str(c.get("name")) for c in calls]),
        "errors": sorted(errors),
    }


def structural_signature(snapshot: dict) -> str:
    canonical = json.dumps(signature_parts(snapshot), sort_keys=True, separators=(",", ":"))
    return f"{VERSION}:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:16]}"
