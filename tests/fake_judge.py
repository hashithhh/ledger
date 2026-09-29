"""A FAKE OpenAI-compatible judge for tests. Never a real model.

Default behaviour: returns a valid judgement whose score is read from a `FAKE_SCORE=<x>` marker
in the prompt (so a test controls the score through the turn it ingests), else 0.9.
"""

from __future__ import annotations

import json
import re
import threading

import httpx

SCORE_RE = re.compile(r"FAKE_SCORE=([0-9.]+)")


class FakeJudge:
    def __init__(self):
        self.calls = 0
        self.bodies: list[dict] = []
        self.garbage_first = 0  # return unparseable content for this many calls first
        self.status = 200
        self.finish_reason = "stop"
        self._lock = threading.Lock()

    def respond(self, body: dict) -> tuple[int, dict]:
        with self._lock:
            self.calls += 1
            self.bodies.append(body)
            n = self.calls
        if self.status != 200:
            return self.status, {"error": {"message": "FAKE failure"}}
        prompt = body["messages"][-1]["content"]
        if n <= self.garbage_first:
            content = "Sure! ```json {not valid json}```"
        else:
            m = SCORE_RE.search(prompt)
            score = float(m.group(1)) if m else 0.9
            content = json.dumps(
                {"score": score, "rationale": f"FAKE rationale (score {score})", "low_confidence": False}
            )
        return 200, {
            "id": "fake",
            "model": body["model"],
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": self.finish_reason,
                }
            ],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        }

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            status, payload = self.respond(json.loads(request.content))
            return httpx.Response(status, json=payload)

        return httpx.MockTransport(handler)
