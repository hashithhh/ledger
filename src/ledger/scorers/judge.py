"""OpenAI-compatible judge client, config-driven (base_url, model, api_key_env, temperature,
extra_body). The same client serves a local server (Ollama / LM Studio / llama.cpp) or an API.
The key is read from the environment variable NAMED in config, never from config itself."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

CORE_FIELDS = {"model", "messages", "temperature", "max_tokens"}


class JudgeError(Exception):
    """A judge call failed (transport, HTTP status, or output that failed strict parsing)."""


@dataclass(frozen=True)
class JudgeConfig:
    base_url: str
    model: str
    temperature: float
    api_key_env: str | None = None
    extra_body: dict[str, Any] = field(default_factory=dict)
    max_tokens: int = 1024
    timeout_s: float = 120.0

    def __post_init__(self) -> None:
        if not self.base_url or not self.model:
            raise ValueError("judge base_url and model are required")
        if (
            isinstance(self.temperature, bool)
            or not isinstance(self.temperature, int | float)
            or self.temperature < 0
        ):
            raise ValueError(
                "judge temperature must be a number >= 0 (set it explicitly; there is no default)"
            )
        clash = CORE_FIELDS & set(self.extra_body)
        if clash:
            raise ValueError(f"extra_body may not override {sorted(clash)}")

    @classmethod
    def from_settings(cls, s) -> JudgeConfig | None:
        """None when no judge is configured (then only programmatic scorers can run)."""
        if not s.judge_base_url and not s.judge_model:
            return None
        if s.judge_temperature == "":
            raise ValueError("LEDGER_JUDGE_TEMPERATURE must be set when a judge is configured")
        return cls(
            base_url=s.judge_base_url,
            model=s.judge_model,
            temperature=float(s.judge_temperature),
            api_key_env=s.judge_api_key_env or None,
            extra_body=json.loads(s.judge_extra_body) if s.judge_extra_body else {},
            max_tokens=s.judge_max_tokens,
            timeout_s=s.judge_timeout_s,
        )


@dataclass(frozen=True)
class JudgeReply:
    content: str | None
    finish_reason: str | None
    usage: dict | None
    model_reported: str | None
    latency_s: float


class JudgeClient:
    def __init__(self, config: JudgeConfig, transport: httpx.BaseTransport | None = None):
        self.config = config
        headers = {}
        if config.api_key_env:
            key = os.environ.get(config.api_key_env)
            if not key:
                raise ValueError(f"judge api_key_env {config.api_key_env} is not set in the environment")
            headers["Authorization"] = f"Bearer {key}"
        self._url = config.base_url.rstrip("/") + "/chat/completions"
        self._http = httpx.Client(headers=headers, timeout=config.timeout_s, transport=transport)

    def complete(self, prompt: str) -> JudgeReply:
        body = {
            "model": self.config.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            **self.config.extra_body,
        }
        t0 = time.perf_counter()
        try:
            resp = self._http.post(self._url, json=body)
        except httpx.TransportError as exc:
            raise JudgeError(f"judge transport error: {type(exc).__name__}: {exc}") from exc
        latency = time.perf_counter() - t0
        if resp.status_code != 200:
            raise JudgeError(f"judge HTTP {resp.status_code}: {resp.text[:300]}")
        try:
            data = resp.json()
            choice = data["choices"][0]
            return JudgeReply(
                content=choice["message"]["content"],
                finish_reason=choice.get("finish_reason"),
                usage=data.get("usage"),
                model_reported=data.get("model"),
                latency_s=round(latency, 4),
            )
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise JudgeError(f"judge response missing choices[0].message.content: {exc}") from exc

    def close(self) -> None:
        self._http.close()
