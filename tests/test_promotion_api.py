"""Promotion API (vault 3.4, 3.6; ADR-001, ADR-005): list pending, promote, discard, each with a reason.

Every decision is written to audit_log (actor = the API key's label) in the same transaction.
"""

import psycopg
import pytest
from conftest import make_client, make_project

from ledger.config import Settings
from ledger.db import make_pool
from ledger.scoring import build_handler
from ledger.worker import run_once


def _turn(i, calls, name="search"):
    return {"turn_index": i, "input": f"FAKE q{i}", "output": f"FAKE a{i}", "expected_min_steps": 1,
            "tool_calls": [{"name": name, "arguments": {"q": f"x{i}"}}] * calls}  # fmt: skip


@pytest.fixture
def review(db_url):
    """Three cases: two distinct pending failures and one folded duplicate of the first."""
    _, key = make_project(db_url, "demo", store_content=True, label="reviewer-1")
    s = Settings(
        database_url=db_url, scorers=("path_efficiency",), cold_start_min_samples=0, dedup="structural"
    )
    with make_client(db_url, scorers=("path_efficiency",)) as client:
        body = {"trace_id": "t", "turns": [_turn(0, 4), _turn(1, 4, "refund"), _turn(2, 5)]}
        assert (
            client.post("/v1/traces", json=body, headers={"Authorization": f"Bearer {key}"}).status_code
            == 201
        )
        handler = build_handler(s)
        with make_pool(s) as pool:
            pool.wait()
            while run_once(pool, handler, "w", s):
                pass
        with psycopg.connect(db_url) as conn:
            ids = [r[0] for r in conn.execute("SELECT id FROM cases ORDER BY id").fetchall()]
        yield client, {"Authorization": f"Bearer {key}"}, ids, db_url


def _audit(db_url):
    with psycopg.connect(db_url) as conn:
        return conn.execute(
            "SELECT actor, action, subject, reason, details FROM audit_log WHERE action LIKE 'case.promote' "
            "OR action LIKE 'case.discard' ORDER BY id"
        ).fetchall()


def test_pending_lists_only_undecided_cases_with_their_duplicate_count(review):
    client, h, (first, second, dup), _ = review
    items = client.get("/v1/regressions/pending", headers=h).json()["items"]
    assert [i["id"] for i in items] == [first, second]
    assert items[0]["duplicates"] == 1 and items[1]["duplicates"] == 0
    assert items[0]["expected_behaviour_draft"].startswith("4 tool calls")
    assert [i["input"] for i in items] == ["FAKE q0", "FAKE q1"]
    assert {"scorer", "score_value", "threshold", "trace_id", "turn_index", "created_at"} <= set(items[0])


def test_list_filters_by_state(review):
    client, h, (_, _, dup), _ = review
    items = client.get("/v1/regressions?state=duplicate", headers=h).json()["items"]
    assert [i["id"] for i in items] == [dup] and items[0]["decided_by"] == "dedup:structural-v1"
    assert client.get("/v1/regressions?state=nonsense", headers=h).status_code == 422


def test_detail_includes_the_snapshot_and_duplicates(review):
    client, h, (first, _, dup), _ = review
    case = client.get(f"/v1/regressions/{first}", headers=h).json()
    assert case["snapshot"]["input"] == "FAKE q0" and case["duplicate_ids"] == [dup]


def test_promote_requires_expected_behaviour_and_reason(review):
    client, h, (first, _, _), _ = review
    bodies = [
        {},
        {"reason": "FAKE"},
        {"expected_behaviour": "FAKE"},
        {"expected_behaviour": "  ", "reason": "x"},
        {"expected_behaviour": "x", "reason": "   "},
    ]
    for body in bodies:
        assert client.post(f"/v1/regressions/{first}/promote", json=body, headers=h).status_code == 422
    assert client.get(f"/v1/regressions/{first}", headers=h).json()["state"] == "pending"


def test_promote_records_the_decision_and_audits_it(review):
    client, h, (first, _, _), db_url = review
    body = {"expected_behaviour": "FAKE: one search call, then answer", "reason": "FAKE: loops on search"}
    r = client.post(f"/v1/regressions/{first}/promote", json=body, headers=h)
    assert r.status_code == 200
    case = r.json()
    assert (case["state"], case["expected_behaviour"], case["decided_by"], case["decision_reason"]) == (
        "promoted",
        body["expected_behaviour"],
        "reviewer-1",
        body["reason"],
    )
    assert case["decided_at"]
    assert _audit(db_url) == [("reviewer-1", "case.promote", f"case:{first}", body["reason"],
                               {"expected_behaviour": body["expected_behaviour"]})]  # fmt: skip
    assert [i["id"] for i in client.get("/v1/regressions?state=promoted", headers=h).json()["items"]] == [
        first
    ]


def test_the_draft_may_be_confirmed_unchanged(review):
    """ADR-005: the reviewer confirms or edits the pre-filled draft; confirming is an explicit act."""
    client, h, (first, _, _), _ = review
    draft = client.get(f"/v1/regressions/{first}", headers=h).json()["expected_behaviour_draft"]
    body = {"expected_behaviour": draft, "reason": "FAKE ok"}
    r = client.post(f"/v1/regressions/{first}/promote", json=body, headers=h)
    assert r.status_code == 200 and r.json()["expected_behaviour"] == draft


def test_discard_requires_a_reason_and_audits_it(review):
    client, h, (_, second, _), db_url = review
    assert client.post(f"/v1/regressions/{second}/discard", json={}, headers=h).status_code == 422
    r = client.post(
        f"/v1/regressions/{second}/discard", json={"reason": "FAKE: expected refund loop"}, headers=h
    )
    assert (
        r.status_code == 200 and r.json()["state"] == "discarded" and r.json()["expected_behaviour"] is None
    )
    assert _audit(db_url) == [
        ("reviewer-1", "case.discard", f"case:{second}", "FAKE: expected refund loop", {})
    ]


def test_a_decided_case_cannot_be_decided_again(review):
    client, h, (first, _, dup), db_url = review
    promote = {"expected_behaviour": "FAKE", "reason": "FAKE"}
    assert client.post(f"/v1/regressions/{first}/promote", json=promote, headers=h).status_code == 200
    assert client.post(f"/v1/regressions/{first}/promote", json=promote, headers=h).status_code == 409
    assert (
        client.post(f"/v1/regressions/{first}/discard", json={"reason": "FAKE"}, headers=h).status_code == 409
    )
    assert client.post(f"/v1/regressions/{dup}/promote", json=promote, headers=h).status_code == 409
    assert len(_audit(db_url)) == 1


def test_other_projects_cannot_see_or_decide(review):
    client, _, (first, _, _), db_url = review
    _, other = make_project(db_url, "other", store_content=True, label="k2")
    h2 = {"Authorization": f"Bearer {other}"}
    assert client.get("/v1/regressions/pending", headers=h2).json()["items"] == []
    assert client.get(f"/v1/regressions/{first}", headers=h2).status_code == 404
    body = {"expected_behaviour": "FAKE", "reason": "FAKE"}
    assert client.post(f"/v1/regressions/{first}/promote", json=body, headers=h2).status_code == 404


def test_unknown_case_is_404_and_no_key_is_401(review):
    client, h, _, _ = review
    assert client.get("/v1/regressions/999999", headers=h).status_code == 404
    assert client.get("/v1/regressions/pending").status_code == 401
    assert client.post("/v1/regressions/1/discard", json={"reason": "x"}).status_code == 401


def test_audit_trail_is_readable_per_case(review):
    client, h, (first, _, dup), _ = review
    client.post(f"/v1/regressions/{first}/promote", json={"expected_behaviour": "FAKE", "reason": "FAKE why"},
                headers=h)  # fmt: skip
    rows = client.get(f"/v1/audit?subject=case:{first}", headers=h).json()["items"]
    assert [(r["actor"], r["action"], r["reason"]) for r in rows] == [
        ("reviewer-1", "case.promote", "FAKE why")
    ]
    assert rows[0]["created_at"]
    dup_rows = client.get(f"/v1/audit?subject=case:{dup}", headers=h).json()["items"]
    assert dup_rows[0]["actor"] == "dedup:structural-v1"
