"""Blindness of the L3 labelling tool (run 7 hardening). SYNTHETIC fixtures only (FAKE text, no real turns).

One test per leak found in run 6 (docs/runbooks/L2-L3-preflight-run6.md section 5, L-1 .. L-6) plus the
run-7 requirements: content-based scorer-output detection, the Ledger database check, empty/fully-rejected
files, and the opaque key map.
"""

import io
import json
import uuid
from pathlib import Path

import psycopg
import pytest

from ledger import labelling
from ledger.labelling import Refused, keys_path_for, label, search_root


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def _turn(i, **extra):
    return {"id": f"FAKE-t{i}", "question": f"FAKE q{i}", "retrieved_context": [f"FAKE ctx{i}"],
            "answer": f"FAKE a{i}", "tool_calls": [], **extra}  # fmt: skip


def _run(turns_path, labels_path, answers="y\ny\n" * 10, **kw):
    out = io.StringIO()
    it = iter(answers.splitlines())
    written, seed = label(turns_path, labels_path, seed=kw.pop("seed", 5), ask=lambda _: next(it, "q"),
                          out=out, **kw)  # fmt: skip
    return written, seed, out.getvalue()


# L-1: scorer/label/case fields nested inside shown fields are stripped, and only a count is reported.
def test_nested_scorer_fields_are_stripped_and_counted(tmp_path):
    rows = [
        _turn(1, tool_calls=[{"name": "search", "arguments": {"q": "x"}, "score": 0.1, "verdict": "LEAK-V",
                              "result": {"Expected_Behaviour": "LEAK-E",
                                         "items": [{"regression-kind": "LEAK-K"}]}}],
              retrieved_context=[{"text": "FAKE ctx", "label": "LEAK-L", "judgement": "LEAK-J"}]),
        _turn(2),
    ]  # fmt: skip
    _, _, shown = _run(_write(tmp_path / "data" / "turns.jsonl", rows), tmp_path / "labels.jsonl")
    assert "LEAK-" not in shown and '"score"' not in shown
    assert "FAKE ctx" in shown and '"search"' in shown and '"q": "x"' in shown
    assert "stripped from 1;" in shown


# L-2: the id is never shown; a stable opaque key is, and the key map file resolves it.
def test_ids_are_never_shown_and_the_key_map_resolves_them(tmp_path):
    turns = _write(tmp_path / "data" / "turns.jsonl", [_turn(1), {**_turn(2), "id": "FAKE-t2-expected-fail"}])
    labels = tmp_path / "labels.jsonl"
    _, _, shown = _run(turns, labels)
    assert "FAKE-t1" not in shown and "expected-fail" not in shown
    keymap = {json.loads(x)["key"]: json.loads(x)["id"]
              for x in keys_path_for(labels).read_text(encoding="utf-8").splitlines()}  # fmt: skip
    assert set(keymap.values()) == {"FAKE-t1", "FAKE-t2-expected-fail"}
    assert all(f"key={k}" in shown for k in keymap)
    # stable: a second session with the same seed derives the same keys (and appends nothing new)
    labels.unlink()
    _run(turns, labels)
    assert len(keys_path_for(labels).read_text(encoding="utf-8").splitlines()) == 2


# Hidden from the labeller (b): source, _meta (incl. message ids), and any other top-level field.
def test_metadata_and_other_fields_are_hidden(tmp_path):
    row = _turn(1, source="LEAK-SOURCE", kind="LEAK-KIND", case_id="LEAK-CASE",
                _meta={"message_id": "LEAK-MSG", "model_used": "LEAK-MODEL"})  # fmt: skip
    _, _, shown = _run(_write(tmp_path / "data" / "turns.jsonl", [row]), tmp_path / "labels.jsonl")
    assert "LEAK-" not in shown


# Flagging (b): shown text that names a seeded fault kind or embeds a scorer field is counted, not hidden.
def test_text_naming_a_fault_kind_is_flagged_by_count(tmp_path):
    rows = [_turn(1, answer="FAKE answer about path_loop"),
            _turn(2, retrieved_context=['FAKE {"score": 0.2}']), _turn(3)]  # fmt: skip
    _, _, shown = _run(_write(tmp_path / "data" / "turns.jsonl", rows), tmp_path / "labels.jsonl")
    assert "flagged 2 " in shown


# L-3 / (c): scorer output is found by content whatever the file is called, in JSON lines, JSON and text.
@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("judgements.jsonl", '{"turn": "FAKE-t2", "verdict": "fail"}\n'),
        ("export.json", json.dumps({"rows": [{"ref": "FAKE-t1", "result": {"score": 0.3}}]}, indent=2)),
        ("notes.txt", "FAKE-t1 got score 0.4 from the judge\n"),
        ("nested/deeper/out.log", '{"x": 1}\n{"id": "FAKE-t2", "rationale": "FAKE"}\n'),
    ],
)
def test_scorer_output_is_detected_by_content_not_name(tmp_path, name, content):
    turns = _write(tmp_path / "data" / "turns.jsonl", [_turn(1), _turn(2)])
    (tmp_path / "results" / name).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / "results" / name).write_text(content, encoding="utf-8")
    with pytest.raises(Refused, match="scorer output for 1 of these turns"):
        _run(turns, tmp_path / "labels.jsonl")


def test_files_without_scores_or_without_these_ids_do_not_refuse(tmp_path):
    turns = _write(tmp_path / "data" / "turns.jsonl", [_turn(1)])
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "a.jsonl").write_text('{"id": "FAKE-t1", "question": "FAKE"}\n', encoding="utf-8")
    (tmp_path / "results" / "b.jsonl").write_text('{"id": "FAKE-other", "score": 0.1}\n', encoding="utf-8")
    written, _, _ = _run(turns, tmp_path / "labels.jsonl")
    assert written == 1


# (c) second half: a turns file that itself looks like scorer output is refused unless explicitly allowed.
@pytest.mark.parametrize("field", ["verdict", "Expected_Behaviour", "regression_kind", "judgement"])
def test_scorer_like_input_is_refused_unless_flagged(tmp_path, field):
    turns = _write(tmp_path / "data" / "turns.jsonl", [_turn(1, **{field: "LEAK-TOP"})])
    with pytest.raises(Refused, match="scorer/label fields"):
        _run(turns, tmp_path / "labels.jsonl")
    _, _, shown = _run(turns, tmp_path / "labels.jsonl", allow_scorer_fields=True)
    assert "LEAK-TOP" not in shown and "stripped from 1;" in shown


# L-5 / (e): empty and fully-rejected files exit non-zero with a clear message.
@pytest.mark.parametrize(
    ("rows", "match"),
    [([], "it is empty"), ([{"id": "FAKE-t1", "question": "", "answer": None}], "all 1 turn")],
    ids=["empty", "fully-rejected"],
)
def test_empty_or_fully_rejected_file_exits_non_zero(tmp_path, rows, match, capsys):
    turns = _write(tmp_path / "data" / "turns.jsonl", rows)
    with pytest.raises(Refused, match=match):
        _run(turns, tmp_path / "labels.jsonl")
    code = labelling.main(
        ["--turns", str(turns), "--labels", str(tmp_path / "l.jsonl"), "--skip-ledger-check"]
    )
    assert code == 2 and "no turn to label" in capsys.readouterr().err


# L-6 / (f): the search root is the grandparent (as documented); drive roots and the home dir are refused.
def test_search_root_is_the_grandparent_and_never_home_or_a_drive_root(tmp_path, monkeypatch):
    turns = tmp_path / "probe" / "candidates" / "turns.jsonl"
    assert search_root(turns) == (tmp_path / "probe").resolve()
    assert "GRANDPARENT" in labelling.__doc__
    with pytest.raises(Refused, match="drive root or home"):
        search_root(turns, override=Path(tmp_path.anchor))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    with pytest.raises(Refused, match="drive root or home"):
        search_root(tmp_path / "x" / "turns.jsonl")


def test_the_scan_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(labelling, "MAX_FILES", 3)
    turns = _write(tmp_path / "data" / "turns.jsonl", [_turn(1)])
    for i in range(5):
        (tmp_path / f"f{i}.txt").write_text("x", encoding="utf-8")
    with pytest.raises(Refused, match="narrower --search-root"):
        _run(turns, tmp_path / "labels.jsonl")


# ---------------------------------------------------------------- L-4 / (d): Ledger's own database


def _seed_score(db_url, trace_id):
    with psycopg.connect(db_url) as conn:
        pid = conn.execute("INSERT INTO projects (name) VALUES ('l3-fake') RETURNING id").fetchone()[0]
        conn.execute(
            "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) VALUES (%s, %s, %s, 1)",
            (pid, trace_id, b"\x00" * 32),
        )
        turn = uuid.uuid4().hex * 2
        conn.execute(
            "INSERT INTO turns (turn_id, project_id, trace_id, turn_index, content_stored, tool_calls_meta) "
            "VALUES (%s, %s, %s, 0, false, '[]'::jsonb)",
            (turn, pid, trace_id),
        )
        conn.execute(
            "INSERT INTO scores (turn_id, scorer, scorer_version, value, rationale, low_confidence) "
            "VALUES (%s, 'path_efficiency', 'v', 1.0, 'FAKE', true)",
            (turn,),
        )


def _main(tmp_path, monkeypatch, rows, *extra, stdin="q\n"):
    turns = _write(tmp_path / "data" / "turns.jsonl", rows)
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    return labelling.main(["--turns", str(turns), "--labels", str(tmp_path / "labels.jsonl"), *extra])


def test_refuses_when_ledger_has_scores_for_a_nexus_turn(db_url, tmp_path, monkeypatch, capsys):
    _seed_score(db_url, "nexus-FAKE-msg-1")  # the Nexus adapter names traces nexus-<message_id>
    monkeypatch.setenv("LEDGER_DATABASE_URL", db_url)
    rows = [_turn(1, _meta={"message_id": "FAKE-msg-1"}), _turn(2)]
    assert _main(tmp_path, monkeypatch, rows) == 2
    assert "already has scores for 1 of these turns" in capsys.readouterr().err


def test_runs_when_ledger_has_no_scores_for_these_turns(db_url, tmp_path, monkeypatch):
    _seed_score(db_url, "nexus-FAKE-other")
    monkeypatch.setenv("LEDGER_DATABASE_URL", db_url)
    assert _main(tmp_path, monkeypatch, [_turn(1, _meta={"message_id": "FAKE-msg-1"})]) == 0


def test_unset_or_unreachable_ledger_db_needs_the_explicit_flag(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("LEDGER_DATABASE_URL", raising=False)
    assert _main(tmp_path, monkeypatch, [_turn(1)]) == 2
    assert "LEDGER_DATABASE_URL is not set" in capsys.readouterr().err
    monkeypatch.setenv("LEDGER_DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none")
    assert _main(tmp_path, monkeypatch, [_turn(1)]) == 2
    assert "unreachable" in capsys.readouterr().err
    assert _main(tmp_path, monkeypatch, [_turn(1)], "--skip-ledger-check") == 0
    assert "NOT checked" in capsys.readouterr().out
