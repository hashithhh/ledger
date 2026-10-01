"""Generate the 30 fresh L1b evaluation turns (pre-registered in probe/v3/PREREGISTRATION.md).

    .venv/Scripts/python.exe probe/v3/make_turns.py          # from the repo root (needs the ledger package)

Source: the bundled SYNTHETIC helpdesk workload (workloads/synthetic-helpdesk.json) answered by the bundled
deterministic seeded agent (ledger.examples.seeded_agent). No personal data, no model, no labels.

- Selection: the 30 question ids with the smallest sha256("l1b-turns-1:" + id).
- Variety: each selected question gets one of six agent behaviours, chosen by
  sha256("l1b-turns-1:kind:" + id) mod 6 over (none, prompt_change, retrieval_degrade, hallucination,
  tool_schema_break, path_loop). The behaviour is NOT written to the turns file (it is not a label; it can be
  recomputed from this script).
- Output: probe/v3/data/turns.jsonl, one turn per line in the P0 turn format
  {id, question, retrieved_context, answer, tool_calls, source, _meta}; ids are "l1b-<question id>".
Refuses to overwrite an existing turns file.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ledger.examples.seeded_agent import SeededAgent  # noqa: E402
from ledger.workload import load_workload  # noqa: E402

SEED = "l1b-turns-1"
N_TURNS = 30
KINDS = ("none", "prompt_change", "retrieval_degrade", "hallucination", "tool_schema_break", "path_loop")
WORKLOAD = ROOT / "workloads" / "synthetic-helpdesk.json"
OUT = Path(__file__).resolve().parent / "data" / "turns.jsonl"


def _h(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def select(question_ids: list[str]) -> list[str]:
    return sorted(question_ids, key=lambda q: _h(f"{SEED}:{q}"))[:N_TURNS]


def kind_of(question_id: str) -> str:
    return KINDS[int(_h(f"{SEED}:kind:{question_id}")[:8], 16) % len(KINDS)]


def make() -> list[dict]:
    wl = load_workload(WORKLOAD)
    by_id = {q["id"]: q for q in wl.questions}
    turns = []
    for qid in select(list(by_id)):
        kind = kind_of(qid)
        agent = SeededAgent([] if kind == "none" else [kind], rate=1.0)
        res = agent(by_id[qid], wl.documents)
        turns.append({
            "id": f"l1b-{qid}",
            "question": by_id[qid]["question"],
            "retrieved_context": list(res["retrieved_context"]),
            "answer": res["output"],
            "tool_calls": res["tool_calls"],
            "source": "synthetic",
            "_meta": {"generator": "probe/v3/make_turns.py", "seed": SEED, "workload": wl.name,
                      "dataset": wl.dataset, "question_id": qid},
        })  # fmt: skip
    return turns


def main() -> int:
    if OUT.exists():
        print(f"REFUSED: {OUT} exists; the turn set is generated once", file=sys.stderr)
        return 2
    turns = make()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("".join(json.dumps(t, ensure_ascii=False) + "\n" for t in turns), encoding="utf-8", newline="\n")
    print(f"wrote {len(turns)} turns to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
