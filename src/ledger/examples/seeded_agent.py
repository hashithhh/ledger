"""Seeded-failure example agent: a deterministic helpdesk agent with switchable, known regressions.

SYNTHETIC. It answers the synthetic helpdesk workload (workloads/synthetic-helpdesk.json) by lexical
retrieval, one `search_handbook` tool call, and quoting the best-matching sentence. No LLM: the
unchanged agent is correct on every question and fully deterministic, so any injected regression is
ground truth for the scorers, the dedup and the CI gate (L5). Each answer carries the regressions
applied to it in `metadata.seeded`.

Regressions (`REGRESSIONS`), applied to a deterministic `rate` fraction of question ids:
- prompt_change      the answer becomes a vague non-answer (retrieval intact)        -> task completion
- tool_schema_break  search_handbook is called with a renamed, mistyped argument     -> tool-call correctness
- retrieval_degrade  the second-best document is retrieved and quoted                -> task completion
- hallucination      numbers in the answer are altered so the context no longer says them -> groundedness
- path_loop          the identical search is repeated three more times               -> path efficiency

    agent = SeededAgent(["prompt_change"], rate=1.0); agent(question, documents)
    ledger.examples.seeded_agent:agent      reads LEDGER_SEEDED_REGRESSIONS / LEDGER_SEEDED_RATE per call
    python -m ledger.examples.seeded_agent --workload workloads/synthetic-helpdesk.json --port 9000 \\
        [--regressions prompt_change,path_loop] [--rate 1.0]            (HTTP: POST {question_id, question})
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections.abc import Iterable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REGRESSIONS = ("prompt_change", "tool_schema_break", "retrieval_degrade", "hallucination", "path_loop")
MODEL = "seeded-agent/v1 (deterministic, no LLM)"
NON_ANSWER = "I'm not certain about that. Please check the handbook or ask a team lead."
HALLUCINATION_OFFSET = 137  # large enough that altered numbers never collide with the synthetic corpus

TOOLS = [
    {
        "name": "search_handbook",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 5},
            },
            "required": ["query", "top_k"],
            "additionalProperties": False,
        },
    }
]

STOP = set(
    "the a an is are be what which who when where how for of to me can you tell about does do say says "
    "policy handbook according need needs ticket customer asking should them they quick question remind "
    "know i it in on and or my our this that with from by at".split()
)


def _stems(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w[:5] for w in words if w not in STOP}


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=\.)\s+(?=[A-Z])", text.strip()) if s]  # "Co. pays" stays whole


def _rank_docs(query: str, documents: dict[str, dict]) -> list[str]:
    q = _stems(query)
    order = list(documents)
    return sorted(
        order,
        key=lambda d: (
            -len(q & _stems(f"{documents[d].get('title', '')} {documents[d]['text']}")),
            order.index(d),
        ),
    )


def _best_sentence(query: str, text: str) -> str:
    q = _stems(query)
    sentences = _sentences(text)
    return max(sentences, key=lambda s: (len(q & _stems(s)), -sentences.index(s)))


def _alter_numbers(sentence: str) -> str:
    altered = re.sub(r"\d+", lambda m: str(int(m.group()) + HALLUCINATION_OFFSET), sentence)
    return (
        altered
        if altered != sentence
        else sentence.rstrip(".") + f", as of the {HALLUCINATION_OFFSET}th update."
    )


class SeededAgent:
    def __init__(self, regressions: Iterable[str] = (), rate: float = 1.0):
        self.regressions = [r for r in regressions if r]
        unknown = [r for r in self.regressions if r not in REGRESSIONS]
        if unknown:
            raise ValueError(f"unknown regression(s) {unknown}; known: {', '.join(REGRESSIONS)}")
        if not 0.0 <= rate <= 1.0:
            raise ValueError(f"rate must be a fraction in [0, 1], got {rate}")
        self.rate = rate

    def affected(self, question_id: str) -> bool:
        bucket = int(hashlib.sha256(question_id.encode("utf-8")).hexdigest()[:8], 16) / 2**32
        return bucket < self.rate

    def __call__(self, question: dict, documents: dict[str, dict]) -> dict:
        seeded = list(self.regressions) if self.regressions and self.affected(question["id"]) else []
        text = question["question"]
        ranking = _rank_docs(text, documents)
        doc_id = ranking[1] if "retrieval_degrade" in seeded and len(ranking) > 1 else ranking[0]
        doc_text = documents[doc_id]["text"]

        arguments: dict = {"query": text, "top_k": 1}
        if "tool_schema_break" in seeded:
            arguments = {"q": text, "top_k": "1"}  # renamed field, wrong type: the schema catches both
        call = {"name": "search_handbook", "arguments": arguments, "result": {"doc_ids": [doc_id]},
                "error": None, "duration_ms": 0.0}  # fmt: skip
        calls = [call] + ([dict(call) for _ in range(3)] if "path_loop" in seeded else [])

        answer = _best_sentence(text, doc_text)
        if "hallucination" in seeded:
            answer = _alter_numbers(answer)
        if "prompt_change" in seeded:
            answer = NON_ANSWER
        return {
            "output": answer,
            "retrieved_context": [doc_text],
            "tool_calls": calls,
            "tools": TOOLS,
            "model": MODEL,
            "expected_min_steps": 1,
            "metadata": {"seeded": seeded, "doc_id": doc_id, "synthetic": True},
        }


def agent(question: dict, documents: dict[str, dict]) -> dict:
    """Workload-runner entry point; the regressions are read from the environment on every call."""
    regressions = [r.strip() for r in os.environ.get("LEDGER_SEEDED_REGRESSIONS", "").split(",") if r.strip()]
    rate = float(os.environ.get("LEDGER_SEEDED_RATE", "1") or "1")
    return SeededAgent(regressions, rate)(question, documents)


def handler(seeded: SeededAgent, documents: dict[str, dict]) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 - http.server API
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                result = seeded({"id": body["question_id"], "question": body["question"]}, documents)
                status, payload = 200, result
            except (KeyError, ValueError) as exc:
                status, payload = 400, {"error": str(exc)}
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):  # quiet
            pass

    return Handler


def main(argv: list[str] | None = None) -> int:
    from ledger.workload import load_workload

    p = argparse.ArgumentParser(prog="python -m ledger.examples.seeded_agent", allow_abbrev=False)
    p.add_argument("--workload", required=True)
    p.add_argument("--port", type=int, default=9000)
    p.add_argument("--regressions", default="")
    p.add_argument("--rate", type=float, default=1.0)
    args = p.parse_args(argv)
    seeded = SeededAgent([r.strip() for r in args.regressions.split(",")], args.rate)
    documents = load_workload(args.workload).documents
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler(seeded, documents))
    url = f"http://127.0.0.1:{args.port}/answer"
    print(f"seeded agent on {url} regressions={seeded.regressions} rate={args.rate}")
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
