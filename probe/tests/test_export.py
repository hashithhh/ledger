"""export_nexus_turns: shape, safety guards. No database: fetch_rows is faked."""
from __future__ import annotations

import datetime as dt
import json
import re
import uuid

import pytest

import export_nexus_turns as ex
import ledger_judge_probe as probe


def fake_row(**over) -> dict:
    row = {
        "run_id": uuid.UUID(int=1), "message_id": uuid.UUID(int=2),
        "query": "FAKE question?", "answer": "FAKE answer.", "status": "completed",
        "created_at": dt.datetime(2026, 8, 15, 10, 0, tzinfo=dt.timezone.utc),
        "tool_calls": [{"name": "search", "arguments": {"q": "x"}}], "model_used": "fake-agent",
        "retrievals": ["chunk one", "chunk two"],
    }
    row.update(over)
    return row


def test_to_turn_shape_and_meta():
    t = ex.to_turn(fake_row())
    assert t["id"] == f"nexus-{uuid.UUID(int=1)}"
    assert (t["question"], t["answer"], t["source"]) == ("FAKE question?", "FAKE answer.", "synthetic")
    assert t["retrieved_context"] == ["chunk one", "chunk two"]  # rank order preserved from SQL
    assert t["tool_calls"] == [{"name": "search", "arguments": {"q": "x"}}]
    m = t["_meta"]
    assert m["created_at"] == "2026-08-15T10:00:00+00:00"
    assert (m["model_used"], m["n_retrievals"], m["tool_calls_recorded"]) == ("fake-agent", 2, True)


def test_null_tool_calls_are_flagged_not_hidden():
    t = ex.to_turn(fake_row(tool_calls=None, retrievals=None))
    assert t["tool_calls"] == [] and t["_meta"]["tool_calls_recorded"] is False
    assert t["retrieved_context"] == [] and t["_meta"]["n_retrievals"] == 0


def test_candidates_pass_probe_turn_validation():
    turns = [ex.to_turn(fake_row(run_id=uuid.UUID(int=i))) for i in range(3)]
    assert probe.validate_turns(json.loads(json.dumps(turns))) == turns


@pytest.mark.parametrize("dsn,expected", [
    ("postgresql+asyncpg://u:p@h:5432/db", "postgresql://u:p@h:5432/db"),
    ("postgresql://u:p@h/db", "postgresql://u:p@h/db"),
])
def test_normalise_dsn(dsn, expected):
    assert ex.normalise_dsn(dsn) == expected


def test_query_is_select_only():
    words = set(re.findall(r"[a-z_]+", ex.QUERY.lower()))
    assert not words & {"insert", "update", "delete", "drop", "alter", "truncate", "create", "grant"}


def test_refuses_to_write_into_probe_data(tmp_path):
    with pytest.raises(ex.ExportError, match="probe/data"):
        ex.check_out_path(ex.PROBE / "data" / "turns.jsonl")


def test_refuses_to_overwrite(tmp_path):
    out = tmp_path / "c.jsonl"
    out.write_text("x", encoding="utf-8")
    with pytest.raises(ex.ExportError, match="already exists"):
        ex.check_out_path(out)


def test_main_refuses_without_dsn(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv(ex.DSN_ENV, raising=False)
    assert ex.main(["--out", str(tmp_path / "c.jsonl")]) == 2
    assert ex.DSN_ENV in capsys.readouterr().err


def test_main_writes_candidates_and_summary(monkeypatch, capsys, tmp_path):
    seen = {}

    def fake_fetch(dsn):
        seen["dsn"] = dsn
        return [fake_row(), fake_row(run_id=uuid.UUID(int=9), model_used="other", tool_calls=None)]

    monkeypatch.setenv(ex.DSN_ENV, "postgresql+asyncpg://u:secret@h/db")
    monkeypatch.setattr(ex, "fetch_rows", fake_fetch)
    out = tmp_path / "sub" / "c.jsonl"
    assert ex.main(["--out", str(out)]) == 0
    assert seen["dsn"] == "postgresql://u:secret@h/db"
    rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2
    printed = capsys.readouterr().out
    assert "exported 2 candidate turns" in printed and "'fake-agent': 1" in printed
    assert "tool_calls not recorded (null in Nexus): 1" in printed
    assert "secret" not in printed
