"""Ledger callable bridge to Nexus's existing authenticated /agents/query API.

This does not change Nexus. Its synchronous response contains neither retrieved
context nor tool calls, so use it for task-completion-only suites. For L2 context
ingest, keep using the read-only attribution-manifest adapter.
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping
from urllib.parse import urlsplit

import httpx

from ledger.workload import AgentError


class NexusQueryAgent:
    def __init__(
        self,
        url: str,
        token: str,
        *,
        model: str | None = None,
        timeout: float = 120,
        transport: httpx.BaseTransport | None = None,
    ):
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("NEXUS_QUERY_URL must be an http(s) URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("NEXUS_QUERY_URL must not contain credentials, query parameters or fragments")
        if not token or token != token.strip() or any(char.isspace() for char in token):
            raise ValueError("NEXUS_API_TOKEN must be a nonblank token without whitespace")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("NEXUS_QUERY_TIMEOUT must be positive and finite")
        self.url, self._token = url, token
        self.model, self.timeout, self.transport = model, timeout, transport

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None):
        env = os.environ if env is None else env
        url, token = env.get("NEXUS_QUERY_URL", ""), env.get("NEXUS_API_TOKEN", "")
        if not url or not token:
            raise ValueError("set NEXUS_QUERY_URL and NEXUS_API_TOKEN before invoking Nexus")
        return cls(
            url,
            token,
            model=env.get("NEXUS_MODEL") or None,
            timeout=float(env.get("NEXUS_QUERY_TIMEOUT", "120")),
        )

    def __call__(self, question: dict, documents: dict) -> dict:
        # Documents must already be loaded in Nexus; never fabricate retrieved context from this input.
        text = question.get("question")
        if not isinstance(text, str) or not text.strip():
            raise AgentError("Nexus requires a nonblank question")
        payload = {"query": text}
        if self.model:
            payload["model"] = self.model
        try:
            # No transport retry: repeating this request can repeat paid model calls and side effects.
            with httpx.Client(
                timeout=self.timeout, transport=self.transport, follow_redirects=False
            ) as client:
                response = client.post(
                    self.url, json=payload, headers={"Authorization": f"Bearer {self._token}"}
                )
        except httpx.TransportError as exc:
            raise AgentError(f"Nexus transport failed ({type(exc).__name__})") from exc
        if response.status_code != 200:
            # Response bodies can contain user content or credentials; do not persist them as agent errors.
            raise AgentError(f"Nexus query returned HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise AgentError("Nexus query returned invalid JSON") from exc
        if not isinstance(data, dict) or any(
            not isinstance(data.get(field), str) for field in ("response", "model_used", "agent_name")
        ):
            raise AgentError("Nexus query response is missing response/model_used/agent_name strings")
        if not data["response"].strip():
            raise AgentError("Nexus query returned a blank response")
        return {
            "output": data["response"],
            "model": data["model_used"],
            "tool_calls": [],
            "retrieved_context": [],
            "metadata": {
                "adapter": "nexus-query/v1",
                "agent_name": data["agent_name"],
                "tool_calls_available": False,
                "retrieved_context_available": False,
            },
        }


def agent(question: dict, documents: dict) -> dict:
    """Callable for ledger run / ledger.workload; configuration and bearer token come from env."""
    return NexusQueryAgent.from_env()(question, documents)
