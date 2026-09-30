"""L4b candidate dedup signatures (pre-registered in docs/results/l4b-preregistration.md).

Bench-only: production dedup (ledger.dedup, structural-v1) is unchanged and folding stays off (ADR-017).

Allowed inputs are a case's *features*: question, answer, retrieved_context, tool_calls (or
tool_calls_meta) and the score's scorer + details. Never the snapshot metadata (it holds the seeded
root), ids, or the judge's rationale. `features()` is the only place that reads a snapshot, and it drops
everything else.

    S1 structural-v2-support           = structural-v1 parts + answer_support bucket + unsupported_numbers
    S2 structural-v2-support-relevance = S1 + question_match bucket
"""

from __future__ import annotations

import hashlib
import json
import re

from ledger.dedup import signature_parts

_WORD = re.compile(r"[a-z]+")
_NUM = re.compile(r"\d+")


def features(snapshot: dict) -> dict:
    """The label-free view of a case snapshot that every candidate signature may read."""
    score = snapshot.get("score") or {}
    return {
        "content_stored": bool(snapshot.get("content_stored")),
        "question": snapshot.get("input"),
        "answer": snapshot.get("output"),
        "retrieved_context": snapshot.get("retrieved_context"),
        "tool_calls": snapshot.get("tool_calls"),
        "tool_calls_meta": snapshot.get("tool_calls_meta"),
        "score": {"scorer": score.get("scorer"), "details": score.get("details")},
    }


def stems(text: str | None) -> set[str]:
    out = set()
    for w in _WORD.findall((text or "").lower()):
        if len(w) < 4:
            continue
        for suffix in ("ing", "ed", "s"):
            if w.endswith(suffix) and len(w) - len(suffix) >= 3:
                w = w[: -len(suffix)]
                break
        out.add(w)
    return out


def _context_text(feat: dict) -> str:
    ctx = feat.get("retrieved_context") or []
    return "\n".join(str(c) for c in ctx) if isinstance(ctx, list) else str(ctx)


def answer_support(feat: dict, a: float, b: float) -> str:
    ans = stems(feat.get("answer"))
    if not ans:
        return "empty"
    share = len(ans & stems(_context_text(feat))) / len(ans)
    return "none" if share < a else "partial" if share < b else "full"


def unsupported_numbers(feat: dict) -> bool:
    return bool(set(_NUM.findall(feat.get("answer") or "")) - set(_NUM.findall(_context_text(feat))))


def question_match(feat: dict, c: float) -> str:
    q = stems(feat.get("question"))
    if not q:
        return "empty"
    share = len(q & stems(_context_text(feat))) / len(q)
    return "low" if share < c else "high"


def _v1_parts(feat: dict) -> dict:
    # structural-v1's own function, fed only the allowed fields
    allowed = {"tool_calls": feat.get("tool_calls"), "tool_calls_meta": feat.get("tool_calls_meta")}
    return signature_parts({**allowed, "score": feat["score"]})


def _digest(version: str, parts: dict) -> str:
    canonical = json.dumps(parts, sort_keys=True, separators=(",", ":"))
    return f"{version}:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:16]}"


def sig_v1(feat: dict) -> str:
    return _digest("structural-v1", _v1_parts(feat))


def sig_s1(feat: dict, a: float, b: float) -> str:
    parts = _v1_parts(feat)
    if feat.get("content_stored"):
        parts.update(answer_support=answer_support(feat, a, b), unsupported_numbers=unsupported_numbers(feat))
    return _digest("structural-v2-support", parts)


def sig_s2(feat: dict, a: float, b: float, c: float) -> str:
    parts = _v1_parts(feat)
    if feat.get("content_stored"):
        parts.update(answer_support=answer_support(feat, a, b), unsupported_numbers=unsupported_numbers(feat),
                     question_match=question_match(feat, c))  # fmt: skip
    return _digest("structural-v2-support-relevance", parts)


GRID_A = (0.2, 0.3, 0.4, 0.5)
GRID_B = (0.6, 0.7, 0.8, 0.9)
GRID_C = (0.2, 0.3, 0.4, 0.5, 0.6)


def candidates():
    """Every (name, params, function) on the pre-registered grid, in tie-break order (S1, then small)."""
    for a in GRID_A:
        for b in GRID_B:
            if a < b:
                yield "S1", {"a": a, "b": b}, (lambda f, a=a, b=b: sig_s1(f, a, b))
    for a in GRID_A:
        for b in GRID_B:
            if a < b:
                for c in GRID_C:
                    yield "S2", {"a": a, "b": b, "c": c}, (lambda f, a=a, b=b, c=c: sig_s2(f, a, b, c))
