"""P5 and preflight sections 4/6 on the actual exporter, DB schema and blind CLI."""

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb
from test_nexus_adapter import NEXUS_DDL

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "probe/tests/fixtures"


def test_prepare_without_labelling(fresh_db_url, migrated_db_url, tmp_path):
    turns = [json.loads(line) for line in (FIXTURES / "FAKE_turns.jsonl").read_bytes().splitlines()]
    with psycopg.connect(fresh_db_url) as conn:
        conn.execute(NEXUS_DDL)
        conn.execute(
            "CREATE TABLE chat_messages(server_message_id uuid, tool_calls jsonb, "
            "model_used text, created_at timestamptz)"
        )
        for i, t in enumerate(turns, 1):
            rid, mid = uuid.UUID(int=i), uuid.uuid4()
            conn.execute(
                "INSERT INTO attribution_runs(id,message_id,query,answer,created_at) VALUES(%s,%s,%s,%s,%s)",
                (rid, mid, t["question"], t["answer"], f"2026-01-0{i}"),
            )
            conn.execute(
                "INSERT INTO chat_messages VALUES(%s,%s,'fixture',now())", (mid, Jsonb(t["tool_calls"]))
            )
            ctx = t["retrieved_context"]
            for rank, content in enumerate(ctx if isinstance(ctx, list) else [ctx]):
                conn.execute(
                    "INSERT INTO attribution_retrievals(id,run_id,rank,content) VALUES(%s,%s,%s,%s)",
                    (uuid.uuid4(), rid, rank, content),
                )
    env = dict(os.environ, NEXUS_EXPORT_DSN=fresh_db_url, LEDGER_DATABASE_URL=migrated_db_url)
    candidates = tmp_path / "candidates"
    export = candidates / "export.jsonl"
    picked = candidates / "picked.jsonl"
    seen = tmp_path / "seen.jsonl"
    seen.write_text(json.dumps({"id": f"nexus-{uuid.UUID(int=1)}"}))
    l1b_seen = tmp_path / "l1b-seen.jsonl"
    l1b_seen.write_text(json.dumps({"id": f"nexus-{uuid.UUID(int=2)}"}))
    labels = candidates / "owner.jsonl"

    def run(*args, stdin=None):
        return subprocess.run(
            [sys.executable, *args], env=env, check=True, capture_output=True, input=stdin, text=True
        ).stdout

    assert "exported 4" in run("probe/export_nexus_turns.py", "--out", export)
    assert "picked 2" in run(
        "probe/sample_l3.py",
        "--candidates",
        export,
        "--exclude",
        seen,
        l1b_seen,
        "--out",
        picked,
    )
    # Rows 3 and 4 stand for unseen Nexus turns immediately before and at the L2 start.
    assert {json.loads(line)["id"] for line in picked.read_bytes().splitlines()} == {
        f"nexus-{uuid.UUID(int=i)}" for i in (3, 4)
    }
    assert "0 label(s) written" in run(
        "-m", "ledger.labelling", "--turns", picked, "--labels", labels, stdin="q\n"
    )
    assert not labels.exists()
