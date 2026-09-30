"""Nexus adapter (vault 1.7): Nexus attribution manifests -> Ledger traces. Read-only; no Nexus change.

Nexus is never touched here: the tests build a throwaway database with the same table shapes as
Nexus's migrations 0007_attribution / 0008_attribution_claims (read from the Nexus repo, not run) and
fill it with SYNTHETIC rows. Nexus's real database and data are never read by this suite.
"""

import uuid

import psycopg
import pytest
from conftest import create_database, drop_database
from psycopg.types.json import Jsonb

from ledger.adapters import nexus
from ledger.schema import TracePayload

NEXUS_DDL = """
CREATE TABLE attribution_runs (
    id uuid PRIMARY KEY, message_id uuid NOT NULL, user_id uuid,
    query text NOT NULL, answer text NOT NULL,
    route varchar(16) NOT NULL DEFAULT 'both', status varchar(16) NOT NULL DEFAULT 'pending',
    error text, completed_at timestamptz, run_metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE attribution_retrievals (
    id uuid PRIMARY KEY, run_id uuid NOT NULL REFERENCES attribution_runs (id) ON DELETE CASCADE,
    chunk_id uuid, document_id uuid, source varchar(16) NOT NULL DEFAULT 'document', rank integer NOT NULL,
    vector_score float NOT NULL DEFAULT 0, keyword_score float NOT NULL DEFAULT 0,
    hybrid_score float NOT NULL DEFAULT 0, content text NOT NULL, document_title varchar(512),
    created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE attribution_claims (
    id uuid PRIMARY KEY, run_id uuid NOT NULL REFERENCES attribution_runs (id) ON DELETE CASCADE,
    claim_index integer NOT NULL, text text NOT NULL, char_start integer NOT NULL, char_end integer NOT NULL,
    support_score float NOT NULL DEFAULT 0, supported boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
"""

MSG_A = uuid.UUID("00000000-0000-4000-8000-00000000000a")
MSG_B = uuid.UUID("00000000-0000-4000-8000-00000000000b")
USER = uuid.UUID("00000000-0000-4000-8000-0000000000ff")


def _run(conn, message_id, *, status="completed", created="2026-09-01T10:00:00Z", answer="FAKE answer",
         retrievals=(), claims=(), metadata=None):  # fmt: skip
    rid = uuid.uuid4()
    conn.execute(
        "INSERT INTO attribution_runs (id, message_id, user_id, query, answer, route, status, run_metadata, "
        "created_at) VALUES (%s, %s, %s, %s, %s, 'both', %s, %s, %s)",
        (rid, message_id, USER, f"FAKE question for {str(message_id)[-2:]}", answer, status,
         Jsonb(metadata if metadata is not None else {"agent_name": "research", "model_used": "fake-model",
                                                       "chunk_count": len(retrievals), "memory_count": 0}),
         created),
    )  # fmt: skip
    for rank, (source, content) in reversed(list(enumerate(retrievals))):  # inserted out of rank order
        conn.execute(
            "INSERT INTO attribution_retrievals (id, run_id, source, rank, content, document_title) "
            "VALUES (%s, %s, %s, %s, %s, 'FAKE doc')",
            (uuid.uuid4(), rid, source, rank, content),
        )
    for i, supported in enumerate(claims):
        conn.execute(
            "INSERT INTO attribution_claims (id, run_id, claim_index, text, char_start, char_end, "
            "support_score, supported) VALUES (%s, %s, %s, 'FAKE claim', 0, 5, %s, %s)",
            (uuid.uuid4(), rid, i, 0.9 if supported else 0.1, supported),
        )
    return rid


@pytest.fixture
def nexus_db():
    """A synthetic stand-in for Nexus's attribution tables (never Nexus itself)."""
    name, url = create_database()
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(NEXUS_DDL)
        # MSG_A: re-measured; the newer completed run wins over the older one and a later failed one.
        _run(
            conn,
            MSG_A,
            created="2026-09-01T10:00:00Z",
            answer="FAKE old answer",
            retrievals=[("document", "FAKE old")],
        )
        _run(conn, MSG_A, created="2026-09-02T10:00:00Z", answer="FAKE: the budget is 8 minutes.",
             retrievals=[("document", "FAKE: rollback budget is 8 minutes."),
                         ("memory", "FAKE: user prefers short answers")],
             claims=[True, False])  # fmt: skip
        _run(conn, MSG_A, status="failed", created="2026-09-03T10:00:00Z", answer="FAKE failed re-run")
        # MSG_B: only a pending run
        _run(conn, MSG_B, status="pending", created="2026-09-02T11:00:00Z", answer="FAKE pending answer")
    yield url
    drop_database(name)


def test_manifest_maps_to_a_one_turn_trace_without_personal_ids():
    manifest = {
        "run_id": "11111111-1111-4111-8111-111111111111",
        "message_id": str(MSG_A),
        "query": "FAKE q",
        "answer": "FAKE a",
        "route": "both",
        "status": "completed",
        "run_metadata": {
            "agent_name": "research",
            "model_used": "fake-model",
            "chunk_count": 1,
            "memory_count": 1,
        },
        "retrievals": [
            {"source": "document", "content": "FAKE d1"},
            {"source": "memory", "content": "FAKE m1"},
        ],
        "claim_count": 2,
        "unsupported_claim_count": 1,
        "user_id": str(USER),
    }
    trace = nexus.manifest_to_trace(manifest, dataset="synthetic-test")
    TracePayload.model_validate(trace)
    assert trace["trace_id"] == f"nexus-{MSG_A}"
    assert trace["agent"] == "research"
    assert trace["metadata"] == {
        "source": "nexus",
        "dataset": "synthetic-test",
        "adapter": nexus.ADAPTER_VERSION,
    }
    (turn,) = trace["turns"]
    assert (turn["turn_index"], turn["input"], turn["output"], turn["model"]) == (
        0,
        "FAKE q",
        "FAKE a",
        "fake-model",
    )
    assert turn["retrieved_context"] == ["FAKE d1", "FAKE m1"]
    assert turn["tool_calls"] == []
    assert turn["metadata"]["nexus_run_id"] == manifest["run_id"]
    assert turn["metadata"]["retrieval_sources"] == ["document", "memory"]
    assert (turn["metadata"]["claim_count"], turn["metadata"]["unsupported_claim_count"]) == (2, 1)
    assert str(USER) not in repr(trace)


def test_dataset_label_is_required():
    with pytest.raises(ValueError, match="dataset"):
        nexus.manifest_to_trace({"message_id": str(MSG_A), "query": "q", "answer": "a"}, dataset=" ")


def test_fetch_takes_the_latest_completed_run_per_message_in_rank_order(nexus_db):
    with psycopg.connect(nexus_db) as conn:
        manifests = nexus.fetch_manifests(conn)
    by_msg = {m["message_id"]: m for m in manifests}
    assert set(by_msg) == {str(MSG_A), str(MSG_B)}
    a = by_msg[str(MSG_A)]
    assert a["answer"] == "FAKE: the budget is 8 minutes." and a["status"] == "completed"
    assert [r["content"] for r in a["retrievals"]] == [
        "FAKE: rollback budget is 8 minutes.",
        "FAKE: user prefers short answers",
    ]
    assert (a["claim_count"], a["unsupported_claim_count"]) == (2, 1)
    assert by_msg[str(MSG_B)]["status"] == "pending"  # no completed run: the latest non-failed one
    assert all("user_id" not in m for m in manifests)


def test_fetch_is_read_only(nexus_db):
    with psycopg.connect(nexus_db) as conn:
        nexus.fetch_manifests(conn)
        assert conn.read_only is True
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            conn.execute("DELETE FROM attribution_runs")


def test_fetch_since_and_limit(nexus_db):
    with psycopg.connect(nexus_db) as conn:
        assert [m["message_id"] for m in nexus.fetch_manifests(conn, since="2026-09-02T10:30:00Z")] == [
            str(MSG_B)
        ]
    with psycopg.connect(nexus_db) as conn:
        assert len(nexus.fetch_manifests(conn, limit=1)) == 1


def test_import_end_to_end_is_idempotent(nexus_db, live_api, monkeypatch, capsys):
    base_url, key, _, db_url = live_api
    monkeypatch.setenv("LEDGER_TEST_KEY", key)
    argv = ["--nexus-dsn", nexus_db, "--ledger-url", base_url, "--api-key-env", "LEDGER_TEST_KEY",
            "--dataset", "synthetic-test"]  # fmt: skip
    assert nexus.main(argv) == 0
    assert "imported 2 traces (2 new, 0 replayed, 0 failed)" in capsys.readouterr().out
    assert nexus.main(argv) == 0
    assert "imported 2 traces (0 new, 2 replayed, 0 failed)" in capsys.readouterr().out
    with psycopg.connect(db_url) as conn:
        rows = conn.execute("SELECT trace_id, metadata->>'dataset' FROM traces ORDER BY trace_id").fetchall()
    assert rows == [(f"nexus-{MSG_A}", "synthetic-test"), (f"nexus-{MSG_B}", "synthetic-test")]


def test_import_never_takes_the_key_on_the_command_line(nexus_db):
    with pytest.raises(SystemExit):
        nexus.main(
            ["--nexus-dsn", nexus_db, "--ledger-url", "http://x", "--api-key", "ldg_x", "--dataset", "d"]
        )
