"""Blind labelling tool (L3, owner-side): shows only allow-listed turn fields, refuses when scored."""

import io
import json

import pytest

from ledger.labelling import Refused, label


def _turns(tmp_path, extra=None):
    d = tmp_path / "data"
    d.mkdir()
    rows = [
        {"id": "t1", "question": "Q one?", "retrieved_context": ["C one"], "answer": "A one",
         "tool_calls": [], "source": "synthetic", "_meta": {"secret_note": "NOT-SHOWN"}},
        {"id": "t2", "question": "Q two?", "retrieved_context": [], "answer": "A two",
         "tool_calls": [{"name": "x"}]},
    ]  # fmt: skip
    if extra:
        rows[0].update(extra)
    p = d / "turns.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return p


def test_labels_every_turn_with_order_and_shows_only_allowed_fields(tmp_path):
    turns, labels, out = _turns(tmp_path), tmp_path / "labels.jsonl", io.StringIO()
    answers = iter(["y", "n", "n", "y"])
    written, seed = label(turns, labels, seed=7, ask=lambda _: next(answers), out=out)
    assert written == 2 and seed == 7
    recs = [json.loads(x) for x in labels.read_text(encoding="utf-8").splitlines()]
    assert sorted(r["order"] for r in recs) == [1, 2] and {r["id"] for r in recs} == {"t1", "t2"}
    assert all(
        set(r) == {"id", "task_completed", "grounded", "order", "seed", "labelled_at_utc"} for r in recs
    )
    shown = out.getvalue()
    assert "Q one?" in shown and "C one" in shown and "NOT-SHOWN" not in shown and "synthetic" not in shown


def test_refuses_when_scorer_output_mentions_the_turns(tmp_path):
    turns = _turns(tmp_path)
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "calls.jsonl").write_text('{"turn_id": "t2", "score": 0.4}\n', encoding="utf-8")
    with pytest.raises(Refused, match="scorer output"):
        label(turns, tmp_path / "labels.jsonl", seed=1, ask=lambda _: "y", out=io.StringIO())


def test_refuses_a_turns_file_that_carries_scores(tmp_path):
    turns = _turns(tmp_path, extra={"score": 0.9})
    with pytest.raises(Refused, match="scorer/label fields"):
        label(turns, tmp_path / "labels.jsonl", seed=1, ask=lambda _: "y", out=io.StringIO())


def test_resume_keeps_the_recorded_seed_and_skips_done(tmp_path):
    turns, labels = _turns(tmp_path), tmp_path / "labels.jsonl"
    first = iter(["y", "y", "q"])
    assert label(turns, labels, seed=11, ask=lambda _: next(first), out=io.StringIO()) == (1, 11)
    rest = iter(["n", "n"])
    assert label(turns, labels, seed=None, ask=lambda _: next(rest), out=io.StringIO()) == (1, 11)
    assert len(labels.read_text(encoding="utf-8").splitlines()) == 2
