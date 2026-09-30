"""L4 dedup harness (vault 3.3): labelled pair set from seeded ground truth; structural baseline.

Labels are NOT hand-made: two cases are true duplicates iff the seeded agent injected the same
regression kind into both and the same scorer failed (vault 1.10: seeded agent = ground truth for
dedup). LLM scorers are graded by a DETERMINISTIC reference judge that knows the synthetic answers.
"""

from pathlib import Path

import pytest
from conftest import admin_url

from ledger import workload as wl
from ledger.bench import l4
from ledger.bench.reference_judge import grade
from ledger.examples.seeded_agent import SeededAgent
from ledger.scorers.llm import PROMPTS_DIR, render

WORKLOAD = wl.load_workload(Path(__file__).resolve().parents[1] / "workloads" / "synthetic-helpdesk.json")
EXPECTED = {q["question"]: q["expected"] for q in WORKLOAD.questions}


def _prompt(kind, question, answer, context):
    template = (PROMPTS_DIR / f"{kind}.canonical.txt").read_text(encoding="utf-8")
    return render(template, {"question": question, "answer": answer, "retrieved_context": context,
                             "tool_calls": []})  # fmt: skip


def test_reference_judge_task_completion_is_an_oracle_on_the_synthetic_workload():
    q = WORKLOAD.questions[0]
    good = grade(_prompt("task_completion", q["question"], q["expected"], []), EXPECTED)
    bad = grade(_prompt("task_completion", q["question"], "I'm not certain.", []), EXPECTED)
    assert good["score"] == 1.0 and bad["score"] == 0.0 and q["expected"] in bad["rationale"]
    unknown = grade(_prompt("task_completion", "FAKE unseen question?", "x", []), EXPECTED)
    assert unknown["score"] == 0.5 and unknown["low_confidence"] is True


def test_reference_judge_groundedness_catches_numbers_absent_from_context():
    q = WORKLOAD.questions[0]
    ctx = [WORKLOAD.documents[q["doc_ids"][0]]["text"]]
    assert grade(_prompt("groundedness", q["question"], q["expected"], ctx), EXPECTED)["score"] == 1.0
    hallucinated = SeededAgent(["hallucination"])(q, WORKLOAD.documents)["output"]
    assert grade(_prompt("groundedness", q["question"], hallucinated, ctx), EXPECTED)["score"] == 0.0
    no_claim = grade(_prompt("groundedness", q["question"], "I'm not certain about that.", ctx), EXPECTED)
    assert no_claim["score"] == 1.0


def test_pair_metrics_on_a_toy_set():
    cases = [
        {"id": 1, "scorer": "s", "root": "a", "signature": "x"},
        {"id": 2, "scorer": "s", "root": "a", "signature": "x"},  # true dup, predicted dup: TP
        {"id": 3, "scorer": "s", "root": "b", "signature": "x"},  # 1-3, 2-3: predicted dup, not true: FP x2
        {"id": 4, "scorer": "s", "root": "b", "signature": "y"},  # 3-4 true dup, not predicted: FN
    ]
    m = l4.pair_metrics(cases)
    assert (m["pairs"], m["tp"], m["fp"], m["fn"], m["tn"]) == (6, 1, 2, 1, 2)
    assert m["precision"] == pytest.approx(1 / 3) and m["recall"] == pytest.approx(0.5)


def test_pair_metrics_with_no_predicted_pairs_reports_precision_as_undefined():
    m = l4.pair_metrics([{"id": 1, "scorer": "s", "root": "a", "signature": "x"},
                         {"id": 2, "scorer": "s", "root": "a", "signature": "y"}])  # fmt: skip
    assert m["precision"] is None and m["recall"] == 0.0


@pytest.mark.slow
def test_a_small_l4_run_builds_a_labelled_pair_set():
    report = l4.run(admin_url(), rate=0.05, keep_database=False)
    cases = report["cases"]
    assert cases and all(c["root"] in {"prompt_change", "tool_schema_break", "retrieval_degrade",
                                       "hallucination", "path_loop"} for c in cases)  # fmt: skip
    assert all(set(c) == {"id", "scorer", "root", "signature"} for c in cases)  # no content in the pair set
    m = report["structural"]
    assert m["pairs"] == len(cases) * (len(cases) - 1) // 2
    assert m["tp"] + m["fn"] == report["true_duplicate_pairs"]
    assert report["embedding_challenger"]["status"] == "NOT MEASURED"
