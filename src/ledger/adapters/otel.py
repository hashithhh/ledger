"""OTel GenAI adapter: an OTLP/JSON trace export -> Ledger trace payloads (stdlib only).

OTel is an input format, not Ledger's data model. The mapping, per trace (OTel traceId):

- one Ledger turn per top-level `invoke_agent` span (gen_ai.operation.name), in start-time order;
  an `invoke_agent` nested under another (a sub-agent) belongs to its parent's turn
- input  = text parts of the last `user` message in gen_ai.input.messages
- output = text parts of the first `assistant` message in gen_ai.output.messages
- model  = gen_ai.request.model on the agent span, else on its first `chat` descendant
- tool_calls = `execute_tool` descendants in start order: gen_ai.tool.name, gen_ai.tool.call.arguments,
  gen_ai.tool.call.result, error from span status (+ error.type), duration from the span times
- retrieved_context = `ledger.retrieved_context` (string array) on the agent span. This is a Ledger
  extension attribute, not OTel semconv: the registry snapshot below has no verified attribute for
  retrieved documents.
- a trace with no `invoke_agent` span, or more than 200 turns, is skipped with a reason (never
  truncated). The Ledger trace_id is `otel-<traceId>`, so re-importing an export is an idempotent
  replay (ADR-009).

GenAI conventions are `Development` stability and have moved to a separate repository; the pin below
records exactly what was checked and what was not.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

MAX_TURNS = 200  # = ledger.schema.MAX_TURNS_PER_TRACE (not imported: this module needs no pydantic)

SEMCONV = {
    "registry": (
        "open-telemetry/semantic-conventions@main docs/registry/attributes/gen-ai.md (fetched 2026-09-30)"
    ),
    "release": "UNVERIFIED: no release tag of open-telemetry/semantic-conventions-genai was checked",
    "stability": "development",
    "note": (
        "The gen_ai registry is marked 'Moved to the OpenTelemetry GenAI semantic conventions repository'"
    ),
    "verified_attributes": (
        "gen_ai.operation.name (invoke_agent, execute_tool, chat, retrieval, ...)",
        "gen_ai.agent.name",
        "gen_ai.request.model",
        "gen_ai.tool.name",
        "gen_ai.tool.call.arguments (object; MAY be a JSON string)",
        "gen_ai.input.messages / gen_ai.output.messages (role + parts[type=text, content])",
    ),
    "unverified_attributes": ("gen_ai.tool.call.result", "error.type"),
    "ledger_extensions": ("ledger.retrieved_context",),
}

STATUS_ERROR = {2, "2", "STATUS_CODE_ERROR"}


@dataclass
class Conversion:
    traces: list[dict] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)


def _value(v: dict) -> Any:
    """Decode an OTLP/JSON AnyValue."""
    if "stringValue" in v:
        return v["stringValue"]
    if "boolValue" in v:
        return bool(v["boolValue"])
    if "intValue" in v:
        return int(v["intValue"])
    if "doubleValue" in v:
        return float(v["doubleValue"])
    if "arrayValue" in v:
        return [_value(x) for x in v["arrayValue"].get("values", [])]
    if "kvlistValue" in v:
        return {kv["key"]: _value(kv.get("value", {})) for kv in v["kvlistValue"].get("values", [])}
    if "bytesValue" in v:
        return v["bytesValue"]
    return None


def _attrs(span: dict) -> dict[str, Any]:
    return {a["key"]: _value(a.get("value", {})) for a in span.get("attributes", [])}


def _structured(value: Any) -> Any:
    """Attributes that are objects MAY arrive as JSON strings (semconv note on tool arguments)."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _text(message: dict) -> str:
    parts = message.get("parts") or []
    return "\n".join(
        str(p.get("content", "")) for p in parts if isinstance(p, dict) and p.get("type") == "text"
    )


def _message_text(value: Any, role: str, last: bool) -> str | None:
    messages = _structured(value)
    if not isinstance(messages, list):
        return None
    chosen = [m for m in messages if isinstance(m, dict) and m.get("role") == role]
    if not chosen:
        return None
    return _text(chosen[-1] if last else chosen[0]) or None


def _ms(span: dict) -> float | None:
    try:
        return round((int(span["endTimeUnixNano"]) - int(span["startTimeUnixNano"])) / 1e6, 3)
    except (KeyError, ValueError):
        return None


def _start(span: dict) -> tuple[int, str]:
    return int(span.get("startTimeUnixNano", 0)), span.get("spanId", "")


def _tool_call(span: dict, attrs: dict) -> dict:
    args = _structured(attrs.get("gen_ai.tool.call.arguments"))
    if args is None:
        args = {}
    elif not isinstance(args, dict):
        args = {"_raw": args}
    error = None
    status = span.get("status") or {}
    if status.get("code") in STATUS_ERROR:
        kind = attrs.get("error.type") or "error"
        error = f"{kind}: {status.get('message', '')}".rstrip(": ")
    name = (
        attrs.get("gen_ai.tool.name")
        or span.get("name", "").removeprefix("execute_tool ").strip()
        or "unknown"
    )
    return {
        "name": name,
        "arguments": args,
        "result": _structured(attrs.get("gen_ai.tool.call.result")),
        "error": error,
        "duration_ms": _ms(span),
    }


def _convert_trace(trace_id: str, spans: list[dict]) -> dict | str:
    by_id = {s["spanId"]: s for s in spans}
    attrs = {s["spanId"]: _attrs(s) for s in spans}
    children: dict[str, list[dict]] = {}
    for s in spans:
        children.setdefault(s.get("parentSpanId") or "", []).append(s)

    def op(s: dict) -> str | None:
        return attrs[s["spanId"]].get("gen_ai.operation.name")

    def has_agent_ancestor(s: dict) -> bool:
        parent = by_id.get(s.get("parentSpanId") or "")
        while parent is not None:
            if op(parent) == "invoke_agent":
                return True
            parent = by_id.get(parent.get("parentSpanId") or "")
        return False

    def descendants(s: dict) -> list[dict]:
        out, stack = [], list(children.get(s["spanId"], []))
        while stack:
            d = stack.pop()
            out.append(d)
            stack.extend(children.get(d["spanId"], []))
        return sorted(out, key=_start)

    agents = sorted((s for s in spans if op(s) == "invoke_agent" and not has_agent_ancestor(s)), key=_start)
    if not agents:
        return "no invoke_agent span"
    if len(agents) > MAX_TURNS:
        return f"{len(agents)} agent turns exceeds the {MAX_TURNS}-turn trace bound"

    turns = []
    for index, agent in enumerate(agents):
        a = attrs[agent["spanId"]]
        below = descendants(agent)
        model = a.get("gen_ai.request.model") or next(
            (attrs[d["spanId"]].get("gen_ai.request.model") for d in below if op(d) == "chat"), None
        )
        metadata: dict[str, Any] = {"otel_span_id": agent["spanId"]}
        if (agent.get("status") or {}).get("code") in STATUS_ERROR:
            metadata["error"] = (agent.get("status") or {}).get("message") or "error"
        context = a.get("ledger.retrieved_context") or []
        turns.append(
            {
                "turn_index": index,
                "input": _message_text(a.get("gen_ai.input.messages"), "user", last=True),
                "output": _message_text(a.get("gen_ai.output.messages"), "assistant", last=False),
                "retrieved_context": [str(c) for c in (context if isinstance(context, list) else [context])],
                "tool_calls": [_tool_call(d, attrs[d["spanId"]]) for d in below if op(d) == "execute_tool"],
                "model": model,
                "metadata": metadata,
            }
        )
    return {
        "trace_id": f"otel-{trace_id}",
        "agent": attrs[agents[0]["spanId"]].get("gen_ai.agent.name"),
        "metadata": {"source": "otel", "semconv": SEMCONV["registry"], "otel_trace_id": trace_id},
        "turns": turns,
    }


def convert(export: dict) -> Conversion:
    """Convert an OTLP/JSON ExportTraceServiceRequest into Ledger trace payloads."""
    grouped: dict[str, list[dict]] = {}
    for resource in export.get("resourceSpans", []):
        for scope in resource.get("scopeSpans", []):
            for span in scope.get("spans", []):
                grouped.setdefault(span["traceId"], []).append(span)
    result = Conversion()
    for trace_id in sorted(grouped):
        converted = _convert_trace(trace_id, grouped[trace_id])
        if isinstance(converted, str):
            result.skipped.append((trace_id, converted))
        else:
            result.traces.append(converted)
    return result
