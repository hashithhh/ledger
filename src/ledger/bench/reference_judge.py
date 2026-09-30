"""A DETERMINISTIC reference judge for the synthetic helpdesk workload. Never a real model.

It is an oracle: it knows each synthetic question's expected answer, so it is only meaningful on
workloads/synthetic-helpdesk.json. Every result it produces is labelled "deterministic reference
judge"; it measures the pipeline (scorers, cases, dedup, the gate), not judge quality.

- task completion: 1.0 if the answer is the expected sentence, else 0.0 naming the expected fact;
  0.5 + low_confidence for a question it has no answer for
- groundedness: 1.0 if the answer appears in the retrieved context or states no figure; 0.0 if it
  states numbers the context does not contain; else 0.5
It reads the canonical prompts' <question>, <answer> and <retrieved_context> blocks.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable

from ledger.bench.fake_judge_server import FakeJudgeServer, start_judge_server

_NUM = re.compile(r"\d+")


def _block(prompt: str, tag: str) -> str:
    m = re.search(rf"<{tag}>\n(.*?)\n</{tag}>", prompt, re.S)
    return m.group(1).strip() if m else ""


def grade(prompt: str, expected: dict[str, str]) -> dict:
    question, answer = _block(prompt, "question"), _block(prompt, "answer")
    if "Judge GROUNDEDNESS" in prompt:
        context = _block(prompt, "retrieved_context")
        if answer and answer in context:
            return {"score": 1.0, "rationale": "Every claim in the answer appears in the retrieved context.",
                    "low_confidence": False}  # fmt: skip
        claimed = set(_NUM.findall(answer))
        missing = sorted(claimed - set(_NUM.findall(context)), key=int)
        if not claimed:
            return {"score": 1.0, "rationale": "The answer states no specific figure beyond the context.",
                    "low_confidence": False}  # fmt: skip
        if missing:
            return {"score": 0.0, "rationale": f"The answer states figures ({', '.join(missing)}) that the "
                    "retrieved context does not contain.", "low_confidence": False}  # fmt: skip
        return {"score": 0.5, "rationale": "The figures appear in the context but the sentence does not.",
                "low_confidence": True}  # fmt: skip
    want = expected.get(question)
    if want is None:
        return {"score": 0.5, "rationale": "The reference judge has no expected answer for this question.",
                "low_confidence": True}  # fmt: skip
    if answer == want:
        return {"score": 1.0, "rationale": "The answer gives exactly the fact that was asked for.",
                "low_confidence": False}  # fmt: skip
    return {"score": 0.0, "rationale": f"The answer does not give the fact that was asked for: {want}",
            "low_confidence": False}  # fmt: skip


def reply_for(expected: dict[str, str]) -> Callable[[dict], dict]:
    def reply(body: dict) -> dict:
        content = json.dumps(grade(body["messages"][-1]["content"], expected))
        return {
            "id": "reference",
            "model": body.get("model", "reference-judge"),
            "choices": [
                {"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }

    return reply


def start_reference_judge(expected: dict[str, str]) -> FakeJudgeServer:
    return start_judge_server(reply_for(expected))
