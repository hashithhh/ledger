"""OTel GenAI adapter (vault 1.6): OTLP/JSON spans -> Ledger trace payloads.

OTel is an input format, not the data model (vault Architecture, "OTel caveat"). The fixture is
synthetic and hand-written; attribute names follow the pinned registry snapshot in SEMCONV.
"""

import copy
import json
from pathlib import Path

import pytest

from ledger.adapters.otel import SEMCONV, convert
from ledger.schema import TracePayload

FIXTURE = Path(__file__).parent / "fixtures" / "otel" / "genai_agent_traces.json"


@pytest.fixture
def otlp():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _spans(doc):
    return doc["resourceSpans"][0]["scopeSpans"][0]["spans"]


def test_semconv_pin_is_explicit_and_honest_about_what_was_verified():
    assert SEMCONV["registry"].startswith("open-telemetry/semantic-conventions")
    assert "UNVERIFIED" in SEMCONV["release"]
    assert SEMCONV["stability"] == "development"
    assert "gen_ai.tool.call.result" in SEMCONV["unverified_attributes"]


def test_agent_trace_becomes_one_ledger_trace_with_ordered_turns(otlp):
    result = convert(otlp)
    (trace,) = result.traces
    TracePayload.model_validate(trace)
    assert trace["trace_id"] == "otel-0af7651916cd43dd8448eb211c80319c"
    assert trace["agent"] == "support"
    assert trace["metadata"]["source"] == "otel" and trace["metadata"]["semconv"] == SEMCONV["registry"]
    assert [t["turn_index"] for t in trace["turns"]] == [0, 1]
    first, second = trace["turns"]
    assert (first["input"], first["output"]) == ("FAKE: where is order A-1?", "FAKE: order A-1 shipped.")
    assert (second["input"], second["output"]) == ("FAKE: and order B-2?", "FAKE: B-2 is delayed.")


def test_model_comes_from_the_agent_span_or_its_first_chat_span(otlp):
    first, second = convert(otlp).traces[0]["turns"]
    assert first["model"] == "fake-model-1" and second["model"] == "fake-model-2"


def test_tool_calls_are_the_turns_execute_tool_descendants_in_start_order(otlp):
    first, _ = convert(otlp).traces[0]["turns"]
    lookup, refund = first["tool_calls"]
    assert lookup == {
        "name": "lookup_order",
        "arguments": {"order_id": "A-1"},
        "result": {"status": "FAKE shipped"},
        "error": None,
        "duration_ms": 50.0,
    }
    assert refund["name"] == "refund" and refund["arguments"] == {"amount": 900, "express": False}
    assert refund["error"] == "LimitExceeded: FAKE: over refund limit" and refund["duration_ms"] == 250.0


def test_retrieved_context_uses_the_ledger_extension_attribute(otlp):
    first, second = convert(otlp).traces[0]["turns"]
    assert first["retrieved_context"] == ["FAKE: orders ship within 2 days."]
    assert second["retrieved_context"] == []


def test_a_nested_sub_agent_folds_into_its_parent_turn(otlp):
    _, second = convert(otlp).traces[0]["turns"]
    (call,) = second["tool_calls"]
    assert call["name"] == "carrier_status"
    assert call["arguments"] == {"_raw": "not json {"}  # unparseable arguments are kept, not lost


def test_traces_without_an_agent_span_are_skipped_with_a_reason(otlp):
    result = convert(otlp)
    assert result.skipped == [("5b8efff798038103d269b633813fc60c", "no invoke_agent span")]


def test_conversion_is_deterministic_so_reimport_is_an_idempotent_replay(otlp, api):
    client, key, _, _ = api
    headers = {"Authorization": f"Bearer {key}"}
    once, twice = convert(otlp).traces[0], convert(copy.deepcopy(otlp)).traces[0]
    assert once == twice
    first = client.post("/v1/traces", json=once, headers=headers)
    again = client.post("/v1/traces", json=twice, headers=headers)
    assert first.status_code == 201 and again.status_code == 201
    assert again.headers.get("Idempotent-Replay") == "true"
    turn = client.get(f"/v1/turns/{first.json()['turn_ids'][0]}", headers=headers).json()
    assert [c["name"] for c in turn["tool_calls"]] == ["lookup_order", "refund"]


def test_span_order_in_the_file_does_not_matter(otlp):
    shuffled = copy.deepcopy(otlp)
    _spans(shuffled).reverse()
    assert convert(shuffled).traces == convert(otlp).traces


def test_structured_messages_are_accepted_as_well_as_json_strings(otlp):
    doc = copy.deepcopy(otlp)
    agent_span = _spans(doc)[0]
    for attr in agent_span["attributes"]:
        if attr["key"] == "gen_ai.input.messages":
            attr["value"] = {
                "arrayValue": {"values": [{"kvlistValue": {"values": [
                    {"key": "role", "value": {"stringValue": "user"}},
                    {"key": "parts", "value": {"arrayValue": {"values": [{"kvlistValue": {"values": [
                        {"key": "type", "value": {"stringValue": "text"}},
                        {"key": "content", "value": {"stringValue": "FAKE structured question"}},
                    ]}}]}}},
                ]}}]}
            }  # fmt: skip
    assert convert(doc).traces[0]["turns"][0]["input"] == "FAKE structured question"


def test_too_many_turns_are_skipped_not_truncated(otlp):
    doc = copy.deepcopy(otlp)
    spans = _spans(doc)
    template = spans[4]
    for i in range(250):
        s = copy.deepcopy(template)
        s["spanId"] = f"d{i:015x}"
        s["startTimeUnixNano"] = str(1790000100000000000 + i)
        spans.append(s)
    result = convert(doc)
    assert result.traces == []
    assert result.skipped[0][0] == "0af7651916cd43dd8448eb211c80319c" and "200" in result.skipped[0][1]


def test_empty_export_converts_to_nothing():
    assert convert({"resourceSpans": []}).traces == []


def test_adapter_needs_no_server_dependencies():
    import subprocess
    import sys

    code = (
        "import sys; import ledger.adapters.otel; "
        "print(','.join(m for m in ('fastapi', 'psycopg', 'pydantic') if m in sys.modules))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == ""
