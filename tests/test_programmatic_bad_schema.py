"""tool_call_correctness on a declared tool whose JSON schema cannot be used (unknown type, unresolvable or
dangling $ref): the scorer still returns a Score, counts that call as not correct, and says why.

Regression for the 2026-10-02 finding from tests/test_review_scorer_base.py: only SchemaError was caught, so
UnknownType and $ref resolution errors escaped the scorer and the job would be retried until dead.
"""

import http.server
import threading

import pytest

from ledger.scorers.base import TurnView
from ledger.scorers.programmatic import ToolCallCorrectnessScorer


def _turn(parameters):
    calls = [{"name": "search", "arguments": {"q": "x"}}]
    return TurnView(
        turn_id="t" * 64, project_id=1, content_stored=True, input="FAKE q", output="FAKE a",
        retrieved_context=[], tool_calls=calls,
        tool_calls_meta=[{"name": "search", "error": False, "duration_ms": None}],
        tools_declared=[{"name": "search", "parameters": parameters}], agent_model=None,
        expected_min_steps=None, metadata={},
    )  # fmt: skip


@pytest.mark.parametrize(
    "parameters",
    [{"type": "no-such-type"}, {"$ref": "https://example.invalid/schema.json"}, {"$ref": "#/$defs/missing"}],
    ids=["unknown type", "unresolvable remote $ref", "dangling local $ref"],
)
def test_unusable_declared_schema_is_scored_not_raised(parameters):
    s = ToolCallCorrectnessScorer().score(_turn(parameters))
    assert s.value == 0.0
    assert "0/1 tool calls were correct" in s.rationale
    assert "declared schema" in s.rationale


def test_valid_schema_still_validates_arguments():
    s = ToolCallCorrectnessScorer().score(_turn({"type": "object", "properties": {"q": {"type": "integer"}}}))
    assert s.value == 0.0 and "arguments invalid" in s.rationale
    s = ToolCallCorrectnessScorer().score(_turn({"type": "object", "properties": {"q": {"type": "string"}}}))
    assert s.value == 1.0


def test_a_schema_cannot_make_the_worker_send_a_request():
    """The schema comes from the holder of the agent's key. A remote $ref used to be downloaded."""
    requests = []

    class Internal(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"type": "object"}')

        def log_message(self, *args):
            pass

    with http.server.HTTPServer(("127.0.0.1", 0), Internal) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        score = ToolCallCorrectnessScorer().score(_turn({"$ref": f"http://127.0.0.1:{server.server_port}/x"}))
        server.shutdown()
    assert requests == []
    assert score.value == 0.0 and "unresolvable $ref" in score.rationale


def test_references_inside_the_schema_still_work_and_an_endless_one_is_reported():
    local = {"$defs": {"n": {"type": "integer"}}, "properties": {"q": {"$ref": "#/$defs/n"}}}
    assert "is not of type 'integer'" in ToolCallCorrectnessScorer().score(_turn(local)).rationale
    endless = ToolCallCorrectnessScorer().score(_turn({"$ref": "#"}))
    assert endless.value == 0.0 and "cannot be used" in endless.rationale
