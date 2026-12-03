"""Contract tests for the Ledger-side Nexus query bridge; no live Nexus calls."""

import json

import httpx
import pytest

from ledger.adapters.nexus_agent import NexusQueryAgent
from ledger.workload import AgentError

URL = "https://nexus.example/api/v1/agents/query"


def test_native_query_contract_and_explicitly_missing_evidence():
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "response": "FAKE answer",
                "model_used": "fake-model",
                "agent_name": "research",
            },
        )

    agent = NexusQueryAgent(URL, "fake-token", model="fake-model", transport=httpx.MockTransport(respond))
    result = agent({"id": "q1", "question": "FAKE question"}, {"doc": {"text": "not retrieved"}})
    assert json.loads(requests[0].content) == {"query": "FAKE question", "model": "fake-model"}
    assert requests[0].headers["Authorization"] == "Bearer fake-token"
    assert result["output"] == "FAKE answer" and result["model"] == "fake-model"
    assert result["retrieved_context"] == [] and result["tool_calls"] == []
    assert not result["metadata"]["tool_calls_available"]
    assert not result["metadata"]["retrieved_context_available"]


@pytest.mark.parametrize("status", [301, 401, 403, 429, 500])
def test_http_errors_are_not_retried_or_copied_into_the_trace(status):
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(
            status, text="secret-response-body", headers={"Location": "https://other.example"}
        )

    agent = NexusQueryAgent(URL, "fake-token", transport=httpx.MockTransport(respond))
    with pytest.raises(AgentError, match=f"HTTP {status}") as caught:
        agent({"question": "FAKE"}, {})
    assert "secret-response-body" not in str(caught.value)
    assert len(requests) == 1


@pytest.mark.parametrize(
    "body", [[], {}, {"response": None}, {"response": 123}, {"response": "answer", "agent_name": "research"}]
)
def test_malformed_native_response_is_an_agent_error(body):
    agent = NexusQueryAgent(
        URL, "fake-token", transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    )
    with pytest.raises(AgentError, match="missing"):
        agent({"question": "FAKE"}, {})


def test_invalid_json_and_transport_errors_are_agent_errors():
    for handler, message in [
        (lambda request: httpx.Response(200, text="not-json"), "invalid JSON"),
        (lambda request: (_ for _ in ()).throw(httpx.ReadTimeout("secret")), "transport failed"),
    ]:
        agent = NexusQueryAgent(URL, "fake-token", transport=httpx.MockTransport(handler))
        with pytest.raises(AgentError, match=message) as caught:
            agent({"question": "FAKE"}, {})
        assert "secret" not in str(caught.value)


@pytest.mark.parametrize(
    "url",
    ["", "ftp://nexus.example", "https://user:pass@nexus.example", URL + "?token=secret", URL + "#fragment"],
)
def test_credentials_and_non_http_urls_are_refused(url):
    with pytest.raises(ValueError):
        NexusQueryAgent(url, "fake-token")


def test_missing_credentials_and_invalid_timeouts_fail_before_calls():
    with pytest.raises(ValueError, match="set NEXUS_QUERY_URL"):
        NexusQueryAgent.from_env({})
    for timeout in (0, -1, float("inf"), float("nan")):
        with pytest.raises(ValueError, match="positive"):
            NexusQueryAgent(URL, "fake-token", timeout=timeout)
    instance = NexusQueryAgent.from_env({"NEXUS_QUERY_URL": URL, "NEXUS_API_TOKEN": "fake-token"})
    assert instance.model is None and instance.timeout == 120
    with pytest.raises(AgentError, match="nonblank"):
        instance({"question": ""}, {})


@pytest.mark.parametrize("empty", ["", "  "])
def test_blank_nexus_response_is_an_agent_error(empty):
    response = {"response": empty, "model_used": "fixture", "agent_name": "fixture"}
    agent = NexusQueryAgent(
        "http://fixture/query",
        "fixture",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response)),
    )
    with pytest.raises(AgentError):
        agent({"question": "FAKE?"}, {})
