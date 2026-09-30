"""The Python client (vault 1.6): LedgerClient (thin HTTP) + Tracer / @trace (never blocks the agent).

Synthetic data only. Retries are safe because POST /v1/traces is idempotent on trace_id (ADR-009).
"""

import asyncio
import json
import subprocess
import sys
import threading

import httpx
import pytest

from ledger.client import LedgerClient, LedgerError, TraceConflict, Tracer
from ledger.schema import TracePayload

KEY = "ldg_0123abcd_" + "0" * 64


def _client(handler, **kw):
    sleeps = []
    c = LedgerClient(
        "http://ledger.test", KEY, transport=httpx.MockTransport(handler), sleep=sleeps.append, **kw
    )
    return c, sleeps


def _payload(trace_id="t1"):
    return {"trace_id": trace_id, "turns": [{"turn_index": 0, "input": "FAKE q", "output": "FAKE a"}]}


# --- LedgerClient


def test_post_trace_sends_bearer_json_and_returns_body():
    seen = {}

    def handler(req):
        seen.update(auth=req.headers["authorization"], body=json.loads(req.content), path=req.url.path)
        return httpx.Response(201, json={"trace_id": "t1", "turn_ids": ["a" * 64]})

    c, _ = _client(handler)
    assert c.post_trace(_payload()) == {"trace_id": "t1", "turn_ids": ["a" * 64]}
    assert seen == {"auth": f"Bearer {KEY}", "body": _payload(), "path": "/v1/traces"}


def test_429_is_retried_honouring_retry_after():
    codes = iter([429, 429, 201])

    def handler(req):
        code = next(codes)
        return httpx.Response(
            code, headers={"Retry-After": "3"} if code == 429 else {}, json={"turn_ids": []}
        )

    c, sleeps = _client(handler)
    c.post_trace(_payload())
    assert sleeps == [3.0, 3.0]


def test_5xx_and_network_errors_back_off_exponentially_then_give_up():
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) % 2:
            raise httpx.ConnectError("refused", request=req)
        return httpx.Response(503, json={"detail": "unavailable"})

    c, sleeps = _client(handler, max_retries=3, backoff_s=0.5, max_backoff_s=10.0)
    with pytest.raises(LedgerError, match="503|refused"):
        c.post_trace(_payload())
    assert len(calls) == 4 and sleeps == [0.5, 1.0, 2.0]


def test_backoff_and_retry_after_are_capped():
    codes = iter([429, 503, 201])

    def handler(req):
        return httpx.Response(next(codes), headers={"Retry-After": "600"}, json={})

    c, sleeps = _client(handler, backoff_s=8.0, max_backoff_s=10.0)
    c.post_trace(_payload())
    assert sleeps == [10.0, 10.0]


@pytest.mark.parametrize("code", [400, 401, 413, 422])
def test_client_errors_are_not_retried(code):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(code, json={"detail": "FAKE"})

    c, sleeps = _client(handler)
    with pytest.raises(LedgerError) as exc:
        c.post_trace(_payload())
    assert exc.value.status == code and len(calls) == 1 and sleeps == []


def test_conflict_is_a_distinct_error():
    c, _ = _client(lambda req: httpx.Response(409, json={"detail": {"error": "trace_conflict"}}))
    with pytest.raises(TraceConflict):
        c.post_trace(_payload())


def test_client_module_needs_no_server_dependencies():
    """`pip install ledger-eval` (httpx only) must be enough for the client."""
    code = (
        "import sys; import ledger.client; "
        "bad = [m for m in ('fastapi', 'psycopg', 'pydantic', 'alembic') if m in sys.modules]; "
        "print(','.join(bad))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == ""


# --- Tracer / @trace


class _Recorder:
    def __init__(self, fail=False, block: threading.Event | None = None):
        self.payloads, self.fail, self.block = [], fail, block

    def post_trace(self, payload):
        if self.block is not None:
            self.block.wait(10)
        if self.fail:
            raise LedgerError("FAKE outage", status=503)
        self.payloads.append(payload)
        return {}


def test_trace_records_one_turn_with_tools_context_and_model():
    rec = _Recorder()
    tracer = Tracer(rec, agent="synthetic-agent", model="fake-model", background=False)

    @tracer.tool
    def lookup(order_id: str, verbose: bool = False) -> dict:
        return {"status": "FAKE shipped"}

    @tracer.trace
    def agent(question: str) -> str:
        tracer.record_context(["FAKE: orders ship in 2 days"])
        lookup("A-1")
        return "FAKE: it shipped"

    assert agent("FAKE: where is order A-1?") == "FAKE: it shipped"
    (payload,) = rec.payloads
    TracePayload.model_validate(payload)  # the server's schema accepts it as-is
    (turn,) = payload["turns"]
    assert payload["agent"] == "synthetic-agent"
    assert (turn["input"], turn["output"], turn["model"]) == (
        "FAKE: where is order A-1?",
        "FAKE: it shipped",
        "fake-model",
    )
    assert turn["retrieved_context"] == ["FAKE: orders ship in 2 days"]
    (call,) = turn["tool_calls"]
    assert (call["name"], call["arguments"], call["result"], call["error"]) == (
        "lookup",
        {"order_id": "A-1", "verbose": False},
        {"status": "FAKE shipped"},
        None,
    )
    assert call["duration_ms"] >= 0


def test_a_failing_tool_is_recorded_and_the_error_still_raised():
    rec = _Recorder()
    tracer = Tracer(rec, background=False)

    @tracer.tool(name="refund")
    def refund(amount: int):
        raise ValueError("FAKE: over limit")

    @tracer.trace
    def agent(q):
        try:
            refund(900)
        except ValueError:
            return "FAKE: could not refund"

    agent("FAKE q")
    call = rec.payloads[0]["turns"][0]["tool_calls"][0]
    assert (
        call["name"] == "refund"
        and call["error"] == "ValueError: FAKE: over limit"
        and call["result"] is None
    )


def test_agent_exception_is_reraised_and_the_turn_still_sent():
    rec = _Recorder()
    tracer = Tracer(rec, background=False)

    @tracer.trace
    def agent(q):
        raise RuntimeError("FAKE crash")

    with pytest.raises(RuntimeError, match="FAKE crash"):
        agent("FAKE q")
    turn = rec.payloads[0]["turns"][0]
    assert turn["output"] is None and turn["metadata"] == {"error": "RuntimeError: FAKE crash"}


def test_nested_traced_calls_make_one_trace():
    rec = _Recorder()
    tracer = Tracer(rec, background=False)

    @tracer.trace
    def inner(q):
        return "FAKE inner"

    @tracer.trace
    def outer(q):
        return inner(q) + " outer"

    outer("FAKE q")
    assert len(rec.payloads) == 1 and rec.payloads[0]["turns"][0]["output"] == "FAKE inner outer"


def test_async_agents_are_traced():
    rec = _Recorder()
    tracer = Tracer(rec, background=False)

    @tracer.tool
    async def search(query: str):
        return ["FAKE doc"]

    @tracer.trace
    async def agent(q):
        await search(q)
        return "FAKE async answer"

    assert asyncio.run(agent("FAKE q")) == "FAKE async answer"
    turn = rec.payloads[0]["turns"][0]
    assert turn["output"] == "FAKE async answer" and turn["tool_calls"][0]["name"] == "search"


def test_tool_outside_a_trace_just_runs():
    tracer = Tracer(_Recorder(), background=False)

    @tracer.tool
    def add(a, b):
        return a + b

    assert add(1, 2) == 3


def test_trace_ids_are_unique_and_valid():
    rec = _Recorder()
    tracer = Tracer(rec, background=False)
    agent = tracer.trace(lambda q: "FAKE")
    for _ in range(20):
        agent("FAKE q")
    ids = [p["trace_id"] for p in rec.payloads]
    assert len(set(ids)) == 20
    for p in rec.payloads:
        TracePayload.model_validate(p)


def test_send_failures_never_reach_the_agent():
    rec = _Recorder(fail=True)
    tracer = Tracer(rec, background=False)
    assert tracer.trace(lambda q: "FAKE ok")("FAKE q") == "FAKE ok"
    assert tracer.stats() == {"sent": 0, "failed": 1, "dropped": 0}


def test_full_queue_drops_instead_of_blocking_the_agent():
    gate = threading.Event()
    rec = _Recorder(block=gate)
    tracer = Tracer(rec, queue_size=2)
    agent = tracer.trace(lambda q: "FAKE")
    for _ in range(10):  # the sender is stuck on the first payload; the agent must not wait
        agent("FAKE q")
    assert tracer.stats()["dropped"] >= 7
    gate.set()
    assert tracer.flush(timeout=10)
    s = tracer.stats()
    assert s["sent"] + s["dropped"] == 10 and s["failed"] == 0
    tracer.close()


# --- end to end against the real API (real Postgres)


def test_tracer_end_to_end_against_the_live_api(live_api):
    base_url, key, _, _ = live_api
    with LedgerClient(base_url, key) as client:
        tracer = Tracer(client, agent="synthetic-agent", model="fake-model")

        @tracer.tool
        def lookup(order_id: str):
            return "FAKE shipped"

        @tracer.trace
        def agent(q):
            lookup("A-1")
            return "FAKE: shipped"

        agent("FAKE: where is A-1?")
        assert tracer.flush(timeout=15)
        tracer.close()
        assert tracer.stats() == {"sent": 1, "failed": 0, "dropped": 0}
        (tid,) = tracer.last_turn_ids()
        turn = client.get_turn(tid)
    assert (turn["input"], turn["output"]) == ("FAKE: where is A-1?", "FAKE: shipped")
    assert turn["tool_calls"][0]["name"] == "lookup"
