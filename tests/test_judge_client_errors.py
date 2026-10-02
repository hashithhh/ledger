"""Error paths of the OpenAI-compatible judge client (src/ledger/scorers/judge.py, non-owner).

Added 2026-10-02 from the coverage gaps (lines 34, 40, 53, 79-82, 97-98, 112-113, 116 were unexercised).
HTTP goes to an httpx.MockTransport; no network.
"""

import json

import httpx
import pytest

from ledger.config import Settings
from ledger.scorers.judge import JudgeClient, JudgeConfig, JudgeError

BASE = {"base_url": "http://fake/v1", "model": "fake-judge", "temperature": 0.3}


@pytest.mark.parametrize("missing", ["base_url", "model"])
def test_config_requires_base_url_and_model(missing):
    with pytest.raises(ValueError, match="base_url and model are required"):
        JudgeConfig(**{**BASE, missing: ""})


@pytest.mark.parametrize("temperature", [True, -0.1, "0.3", None])
def test_config_rejects_bool_negative_or_non_numeric_temperature(temperature):
    with pytest.raises(ValueError, match="temperature must be a number"):
        JudgeConfig(**{**BASE, "temperature": temperature})


def test_from_settings_none_without_a_judge_and_error_without_temperature():
    assert JudgeConfig.from_settings(Settings.from_env({"LEDGER_DATABASE_URL": "postgresql://x/y"})) is None
    s = Settings.from_env({"LEDGER_DATABASE_URL": "postgresql://x/y", "LEDGER_JUDGE_BASE_URL": "http://fake/v1",
                           "LEDGER_JUDGE_MODEL": "m"})  # fmt: skip
    with pytest.raises(ValueError, match="LEDGER_JUDGE_TEMPERATURE must be set"):
        JudgeConfig.from_settings(s)


def test_api_key_env_must_be_set_and_is_sent_as_bearer(monkeypatch):
    monkeypatch.delenv("LEDGER_TEST_JUDGE_KEY", raising=False)
    with pytest.raises(ValueError, match="is not set in the environment"):
        JudgeClient(JudgeConfig(**BASE, api_key_env="LEDGER_TEST_JUDGE_KEY"))
    monkeypatch.setenv("LEDGER_TEST_JUDGE_KEY", "test-value-not-a-key")
    seen = []

    def handler(request):
        seen.append(request.headers.get("authorization"))
        choice = {"message": {"content": "{}"}, "finish_reason": "stop"}
        return httpx.Response(200, json={"choices": [choice]})

    config = JudgeConfig(**BASE, api_key_env="LEDGER_TEST_JUDGE_KEY")
    client = JudgeClient(config, transport=httpx.MockTransport(handler))
    client.complete("p")
    client.close()
    assert seen == ["Bearer test-value-not-a-key"]


def _client(handler):
    return JudgeClient(JudgeConfig(**BASE), transport=httpx.MockTransport(handler))


def test_transport_error_becomes_judge_error():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(JudgeError, match="judge transport error: ConnectError"):
        _client(handler).complete("p")


def test_non_200_becomes_judge_error_with_status():
    with pytest.raises(JudgeError, match="judge HTTP 503"):
        _client(lambda r: httpx.Response(503, text="overloaded")).complete("p")


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        json.dumps({"choices": []}).encode(),
        json.dumps({"choices": [{"message": {}}]}).encode(),
        json.dumps({"nope": 1}).encode(),
    ],
    ids=["not-json", "empty-choices", "no-content", "no-choices"],
)
def test_malformed_200_becomes_judge_error(body):
    with pytest.raises(JudgeError, match=r"missing choices\[0\]\.message\.content"):
        _client(lambda r: httpx.Response(200, content=body)).complete("p")


def test_request_body_carries_core_fields_and_extra_body():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                                         "usage": {"total_tokens": 3}, "model": "fake-judge"})  # fmt: skip

    config = JudgeConfig(**BASE, extra_body={"reasoning_effort": "low"})
    reply = JudgeClient(config, transport=httpx.MockTransport(handler)).complete("prompt text")
    assert seen[0] == {"model": "fake-judge", "messages": [{"role": "user", "content": "prompt text"}],
                       "temperature": 0.3, "max_tokens": 1024, "reasoning_effort": "low"}  # fmt: skip
    got = (reply.content, reply.finish_reason, reply.usage, reply.model_reported)
    assert got == ("ok", "stop", {"total_tokens": 3}, "fake-judge")
