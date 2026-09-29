"""A FAKE OpenAI-compatible judge for tests. Never a real model.

Scores are a fixed per-turn base plus deterministic noise, so metrics are
exercised without any network. Behaviours (parse garbage, HTTP failures) are
switched on per test.
"""
from __future__ import annotations

import json
import random
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

TURN_RE = re.compile(r"FAKE-\d+")
BASE_SCORE = {"FAKE-01": 0.9, "FAKE-02": 0.3, "FAKE-03": 0.85, "FAKE-04": 0.1}
GARBAGE = 'Sure! Here is my evaluation:\n```json\n{"score": 0.5, "rationale": "x", "low_confidence": false}\n```'


class FakeJudge:
    def __init__(self, noise: float = 0.05):
        self.noise = noise                # max +/- uniform noise added to the base score
        self.noise_by_host: dict[str, float] = {}
        self.garbage_turns: set[str] = set()
        self.garbage_times: int | None = None   # None = always garbage for those turns
        self.fail_after: int | None = None      # after N successful calls, start failing
        self.fail_status = 503
        self.extra_headers: dict[str, str] = {}
        self.finish_reason = "stop"
        self.honor_constraints = True     # answer JSON to the constraint probe iff response_format is sent
        self.bodies: list[dict] = []      # every request body received
        self.calls = 0                    # every HTTP request received
        self.ok_calls = 0                 # requests answered with 200
        self._garbage_count: dict[str, int] = {}
        self.auth_headers: list[str | None] = []
        self._lock = threading.Lock()

    def respond(self, host: str, body: dict, auth: str | None) -> tuple[int, dict, dict]:
        with self._lock:
            self.calls += 1
            self.auth_headers.append(auth)
            self.bodies.append(body)
            if self.fail_after is not None and self.ok_calls >= self.fail_after:
                return self.fail_status, {"retry-after": "0"}, {"error": {"message": "FAKE failure"}}
            self.ok_calls += 1
            prompt = body["messages"][0]["content"]
            m = TURN_RE.search(prompt)
            turn = m.group(0) if m else None
            if turn in self.garbage_turns:
                n = self._garbage_count.get(turn, 0)
                self._garbage_count[turn] = n + 1
                if self.garbage_times is None or n < self.garbage_times:
                    return 200, dict(self.extra_headers), self._completion(body, GARBAGE)
            if turn is None and "hello" in prompt:  # `check` constraint probe
                constrained = self.honor_constraints and "response_format" in body
                content = ('{"score": 0.5, "rationale": "constrained", "low_confidence": false}'
                           if constrained else "hello")
                return 200, dict(self.extra_headers), self._completion(body, content)
            if turn is None:  # the `check` ping
                return 200, dict(self.extra_headers), self._completion(body, '{"ok": true}')
            noise = self.noise_by_host.get(host, self.noise)
            rng = random.Random(self.calls)
            score = min(1.0, max(0.0, BASE_SCORE[turn] + rng.uniform(-noise, noise)))
            content = json.dumps({"score": round(score, 3), "rationale": f"FAKE rationale for {turn}",
                                  "low_confidence": rng.random() < 0.2})
            return 200, dict(self.extra_headers), self._completion(body, content)

    def _completion(self, body: dict, content: str) -> dict:
        return {"id": "fake", "object": "chat.completion", "model": f"{body['model']}-as-reported",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                             "finish_reason": self.finish_reason}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}}

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            status, headers, payload = self.respond(
                request.url.host, json.loads(request.content), request.headers.get("authorization"))
            return httpx.Response(status, headers=headers, json=payload)
        return httpx.MockTransport(handler)


def serve(judge: FakeJudge) -> tuple[ThreadingHTTPServer, str]:
    """Run the fake judge on a real localhost socket. Returns (server, base_url)."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            status, headers, payload = judge.respond("127.0.0.1", body, self.headers.get("Authorization"))
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/v1"
