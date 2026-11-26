"""A FAKE OpenAI-compatible judge served over HTTP, for harnesses whose workers are separate processes.

Never a real model. POST /v1/chat/completions returns a valid judgement whose score is read from a
`FAKE_SCORE=<x>` marker in the prompt (else 0.9), after a random delay so a crash can land mid-call.

As a process (O4b, an in-cluster judge for the Kubernetes crash test):

    python -m ledger.bench.fake_judge_server --host 0.0.0.0 --port 8000 --delay-min 2 --delay-max 4
"""

from __future__ import annotations

import argparse
import json
import random
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SCORE_RE = re.compile(r"FAKE_SCORE=([0-9.]+)")


def reply(body: dict) -> dict:
    prompt = body["messages"][-1]["content"]
    m = SCORE_RE.search(prompt)
    score = float(m.group(1)) if m else 0.9
    content = json.dumps(
        {"score": score, "rationale": f"FAKE rationale (score {score})", "low_confidence": False}
    )
    return {
        "id": "fake",
        "model": body.get("model", "fake-judge"),
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
    }


@dataclass
class FakeJudgeServer:
    server: ThreadingHTTPServer
    thread: threading.Thread
    delay_s: tuple[float, float]
    calls: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/v1"

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)


def start_fake_judge(delay_s: tuple[float, float] = (0.05, 0.15), seed: int = 0) -> FakeJudgeServer:
    return start_judge_server(reply, delay_s, seed)


def start_judge_server(
    reply_fn: Callable[[dict], dict],
    delay_s: tuple[float, float] = (0.0, 0.0),
    seed: int = 0,
    host: str = "127.0.0.1",
    port: int = 0,
) -> FakeJudgeServer:
    """Serve `reply_fn(request body) -> chat-completion response` on host:port (default 127.0.0.1, random)."""
    rng = random.Random(seed)  # noqa: S311 - timing jitter, not security
    holder: dict[str, FakeJudgeServer] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 - http.server API
            state = holder["s"]
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            with state.lock:
                state.calls += 1
                delay = rng.uniform(*state.delay_s)
            threading.Event().wait(delay)
            data = json.dumps(reply_fn(body)).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer((host, port), Handler)
    thread = threading.Thread(target=server.serve_forever, name="fake-judge", daemon=True)
    holder["s"] = FakeJudgeServer(server, thread, delay_s)
    thread.start()
    return holder["s"]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ledger.bench.fake_judge_server", allow_abbrev=False)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--delay-min", type=float, default=0.05, help="seconds, per call")
    p.add_argument("--delay-max", type=float, default=0.15, help="seconds, per call")
    p.add_argument("--seed", type=int, default=0)
    args = p.parse_args(argv)
    if not 0 <= args.delay_min <= args.delay_max:
        p.error("need 0 <= --delay-min <= --delay-max")
    s = start_judge_server(reply, (args.delay_min, args.delay_max), args.seed, args.host, args.port)
    print(
        f"FAKE judge on {args.host}:{s.server.server_port}, delay {args.delay_min}-{args.delay_max} s",
        flush=True,
    )
    s.thread.join()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
