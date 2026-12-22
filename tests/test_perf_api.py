"""Native PostgreSQL integration; invented CORRECTNESS ONLY evidence, no GPU/model calls."""

import json

import psycopg
import pytest
from alembic import command
from conftest import alembic_cfg, make_client, make_project
from perf_support import baseline_provenance, perf_payload
from psycopg import sql
from psycopg.types.json import Jsonb


@pytest.fixture
def perf_api(db_url):
    pid, key = make_project(db_url, "perf-correctness", label="reviewer")
    with make_client(db_url, cold_start_min_samples=0) as client:
        yield client, {"Authorization": f"Bearer {key}"}, pid, db_url


def record(client, headers, payload):
    response = client.post("/v1/perf/records", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def promoted(client, headers):
    got = record(client, headers, perf_payload(propose=True))
    assert got["case_id"]
    response = client.post(
        f"/v1/perf/cases/{got['case_id']}/promote",
        headers=headers,
        json={"expected_behaviour": "SYNTHETIC approved workload contract", "reason": "CORRECTNESS ONLY"},
    )
    assert response.status_code == 200, response.text
    return got["case_id"]


def test_import_promote_snapshot_replay_and_audit_use_the_native_api(perf_api):
    client, h, pid, url = perf_api
    cid = promoted(client, h)
    run = client.post("/v1/perf/runs", headers=h, json={}).json()
    assert run["state"] == "running" and (run["k"], run["min_passes"]) == (3, 2)
    assert run["snapshot"]["case_id"] == cid and run["snapshot"]["contract_snapshot"]["contract_sha256"]
    body = perf_payload(offset=1000, rates=(95, 95, 94))
    body["run_id"] = run["id"]
    got = record(client, h, body)
    assert got["decision"]["exit_code"] == 0
    finished = client.get(f"/v1/perf/runs/{run['id']}", headers=h).json()
    assert finished["state"] == "passed" and finished["exit_code"] == 0
    assert finished["result"]["attempt_passes"] == [True, True, False]
    actions = [row["action"] for row in client.get("/v1/audit", headers=h).json()["items"]]
    assert {"perf.record", "perf.promote", "perf.run", "perf.decide"} <= set(actions)
    with psycopg.connect(url) as conn:
        assert conn.execute("select count(*) from jobs").fetchone()[0] == 0
        assert conn.execute("select count(*) from cases").fetchone()[0] == 0


@pytest.mark.parametrize(
    "kind,code,reason",
    [
        ("decode", 1, "decode_regressed"),
        ("residency", 1, "residency_changed"),
        ("memory", 2, "vram_envelope_exceeded"),
        ("both", 1, "residency_changed"),
        ("late_guard", 2, "ac_offline"),
        ("incomplete", 2, "invalid_measurement"),
    ],
)
def test_every_whole_run_exit_path_is_persisted_without_early_majority(perf_api, kind, code, reason):
    client, h, _, _ = perf_api
    promoted(client, h)
    run = client.post("/v1/perf/runs", headers=h, json={}).json()
    body = perf_payload(offset=1000, rates=(90, 90, 100) if kind == "decode" else (100, 100, 100))
    if kind in {"residency", "both", "late_guard"}:
        body["evidence"]["residency"][-1]["processor_split"] = "SYNTHETIC-CHANGED"
    if kind in {"memory", "both", "late_guard"}:
        body["evidence"]["gpu"][-1]["memory_used_mib"] = 1200
    if kind == "late_guard":
        body["evidence"]["host"][-1]["ac_online"] = False
    if kind == "incomplete":
        body["evidence"]["attempts"] = body["evidence"]["attempts"][:2]
    body["run_id"] = run["id"]
    got = record(client, h, body)
    assert got["decision"]["exit_code"] == code and reason in got["decision"]["reasons"]
    result = client.get(f"/v1/perf/runs/{run['id']}", headers=h).json()
    assert result["exit_code"] == code and result["state"] != "running"
    assert got["comparisons"]["residency"] and got["comparisons"]["memory"]
    if kind in {"both", "late_guard"}:
        assert set(got["decision"]["signals"]) == {"residency_changed", "vram_envelope_exceeded"}
    # ADR-022: residency_changed (Ollama-only, exit 1) is persisted separately from
    # vram_envelope_exceeded (whole-GPU suspicion, exit 2), in the record and the run row.
    stored = {
        "decode": (False, False),
        "residency": (True, False),
        "memory": (False, True),
        "both": (True, True),
        "late_guard": (True, True),
    }
    if kind in stored:
        signals = got["reason_signals"]
        assert (
            signals["residency_changed"]["present"],
            signals["vram_envelope_exceeded"]["present"],
        ) == stored[kind]
        assert (
            signals["residency_changed"]["exit_code"],
            signals["vram_envelope_exceeded"]["exit_code"],
        ) == (1, 2)
        assert (result["residency_changed"], result["vram_envelope_exceeded"]) == stored[kind]
    if code == 2:
        actions = [x["action"] for x in client.get("/v1/audit", headers=h).json()["items"]]
        assert "perf.condition_invalid" in actions


def test_invalid_evidence_is_retained_but_never_proposes_a_failure_case(perf_api):
    client, h, _, _ = perf_api
    body = perf_payload(propose=True)
    body["evidence"]["host"][-1]["free_ram_gib"] = None
    got = record(client, h, body)
    assert got["decision"]["exit_code"] == 2 and got["case_id"] is None
    stored = client.get(f"/v1/perf/records/{got['id']}", headers=h).json()
    assert stored["evidence"]["host"][-1]["free_ram_gib"] is None
    assert client.get("/v1/perf/cases", headers=h).json()["items"] == []


def test_import_is_idempotent_but_changed_payload_or_reused_replay_is_rejected(perf_api):
    client, h, _, _ = perf_api
    body = perf_payload(propose=True)
    first = record(client, h, body)
    repeat = client.post("/v1/perf/records", headers=h, json=body)
    assert repeat.status_code == 201 and repeat.headers["Idempotent-Replay"] == "true"
    assert repeat.json()["id"] == first["id"]
    body["source"] = "owner"
    assert client.post("/v1/perf/records", headers=h, json=body).status_code == 409


def test_project_scoping_and_explicit_human_decision(perf_api):
    client, h, _, url = perf_api
    got = record(client, h, perf_payload(propose=True))
    cid = got["case_id"]
    assert client.post(f"/v1/perf/cases/{cid}/promote", headers=h, json={"reason": "x"}).status_code == 422
    _, key = make_project(url, "other")
    other = {"Authorization": f"Bearer {key}"}
    assert client.get(f"/v1/perf/cases/{cid}", headers=other).status_code == 404
    assert client.get(f"/v1/perf/records/{got['id']}", headers=other).status_code == 404
    assert (
        client.post(
            f"/v1/perf/cases/{cid}/discard", headers=h, json={"reason": "CORRECTNESS ONLY"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/v1/perf/cases/{cid}/promote", headers=h, json={"expected_behaviour": "x", "reason": "x"}
        ).status_code
        == 409
    )


def test_empty_performance_suite_errors_and_unregistered_k_is_rejected(perf_api):
    client, h, _, _ = perf_api
    run = client.post("/v1/perf/runs", headers=h, json={}).json()
    assert run["state"] == "error" and run["exit_code"] == 2
    for params in ({"k": 1}, {"min_passes": 3}, {"k": True}):
        assert client.post("/v1/perf/runs", headers=h, json=params).status_code == 422


def test_snapshot_and_final_verdict_are_immutable_and_old_evidence_cannot_be_replayed(perf_api):
    client, h, _, url = perf_api
    promoted(client, h)
    run = client.post("/v1/perf/runs", headers=h, json={}).json()
    old = perf_payload()
    old["run_id"] = run["id"]
    assert client.post("/v1/perf/records", headers=h, json=old).status_code == 409
    body = perf_payload(offset=1000)
    body["run_id"] = run["id"]
    record(client, h, body)
    with psycopg.connect(url) as conn:
        with pytest.raises(psycopg.Error):
            with conn.transaction():
                conn.execute("UPDATE perf_runs SET snapshot = '{}' WHERE id = %s", (run["id"],))
        with pytest.raises(psycopg.Error):
            with conn.transaction():
                conn.execute("UPDATE perf_runs SET state = 'error' WHERE id = %s", (run["id"],))


def test_changed_contract_cannot_pass_a_frozen_run(perf_api):
    client, h, _, _ = perf_api
    promoted(client, h)
    run = client.post("/v1/perf/runs", headers=h, json={}).json()
    body = perf_payload(offset=1000)
    from dataclasses import replace

    from ledger.perf_contract import PerfContract

    contract = replace(PerfContract.from_snapshot(body["contract_snapshot"]), model_digest="e" * 64)
    body["contract_snapshot"] = contract.to_snapshot()
    body["evidence"]["contract_sha256"] = contract.sha256
    body["run_id"] = run["id"]
    assert record(client, h, body)["decision"]["exit_code"] == 2


def test_diff_preserves_raw_rates_and_requires_decided_same_contract_runs(perf_api):
    client, h, _, _ = perf_api
    promoted(client, h)
    ids = []
    for offset, rates in ((1000, (150, 150, 150)), (2000, (90, 90, 90))):
        run = client.post("/v1/perf/runs", headers=h, json={}).json()
        body = perf_payload(offset=offset, rates=rates)
        body["run_id"] = run["id"]
        record(client, h, body)
        ids.append(run["id"])
    diff = client.get(f"/v1/perf/diff/{ids[0]}/{ids[1]}", headers=h)
    assert diff.status_code == 200 and diff.json()["rate_a"] == 150 and diff.json()["rate_b"] == 90


def test_0011_migration_roundtrip_leaves_quality_data_intact(fresh_db_url):
    cfg = alembic_cfg(fresh_db_url)
    command.upgrade(cfg, "0010")
    with psycopg.connect(fresh_db_url) as conn:  # plain SQL: the helpers need the current schema
        pid = conn.execute("INSERT INTO projects (name) VALUES ('quality-existing') RETURNING id").fetchone()[
            0
        ]
    command.upgrade(cfg, "0011")
    with psycopg.connect(fresh_db_url) as conn:
        assert (
            conn.execute("SELECT name FROM projects WHERE id = %s", (pid,)).fetchone()[0]
            == "quality-existing"
        )
    command.downgrade(cfg, "0010")
    command.upgrade(cfg, "0011")


def test_guard_results_and_both_comparisons_are_auditable_independently_of_speed(perf_api):
    client, h, _, _ = perf_api
    body = perf_payload(propose=True)
    body["evidence"]["host"][-1]["ac_online"] = False
    got = record(client, h, body)
    assert got["decision"]["exit_code"] == 2
    assert got["guard_results"]["checks"]["ac"]["passed"] is False
    assert got["guard_results"]["checks"]["ram"]["passed"] is True
    assert got["scorers"]["attempts"][0]["value"] == 1  # Available speed is retained, not a valid gate pass.
    loaded = [row for row in got["comparisons"]["memory"] if row["in_scope"]]
    assert loaded[0]["expected_interval"] == {"min_mib": 900, "max_mib": 1100}
    assert loaded[0]["observed_mib"] == 1000
    assert got["comparisons"]["residency"][0]["expected"]["processor_split"] == "SYNTHETIC-GPU"


def test_quality_and_performance_projects_cannot_be_mixed(perf_api):
    client, h, pid, url = perf_api
    record(client, h, perf_payload())
    trace = {"trace_id": "synthetic-quality", "turns": [{"turn_index": 0}]}
    assert client.post("/v1/traces", headers=h, json=trace).status_code == 409
    assert client.post("/v1/eval-runs", headers=h, json={}).status_code == 409
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM traces WHERE project_id=%s", (pid,)).fetchone()[0] == 0
    _, key = make_project(url, "quality-only")
    quality = {"Authorization": f"Bearer {key}"}
    response = client.post("/v1/traces", headers=quality, json=trace)
    assert response.status_code == 201, response.text
    assert client.post("/v1/perf/records", headers=quality, json=perf_payload()).status_code == 409
    # The existing empty-quality behavior remains a pass on its own project.
    assert client.post("/v1/eval-runs", headers=quality, json={}).json()["state"] == "passed"


def test_metadata_only_projects_do_not_store_raw_performance_content(perf_api):
    client, _, _, url = perf_api
    _, key = make_project(url, "private", store_content=False)
    response = client.post(
        "/v1/perf/records", headers={"Authorization": f"Bearer {key}"}, json=perf_payload()
    )
    assert response.status_code == 409
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM perf_records").fetchone()[0] == 0


def test_malformed_required_evidence_is_retained_as_error(perf_api):
    client, h, _, _ = perf_api
    body = perf_payload(propose=True)
    body["evidence"]["attempts"][0][0]["unregistered"] = "extra"
    got = record(client, h, body)
    assert got["decision"]["exit_code"] == 2 and got["case_id"] is None
    assert got["evidence"]["attempts"][0][0]["unregistered"] == "extra"


def other_contract(body, **changes):
    """The same invented evidence bound to a different SYNTHETIC contract identity."""
    from dataclasses import replace

    from ledger.perf_contract import PerfContract

    contract = replace(PerfContract.from_snapshot(body["contract_snapshot"]), **changes)
    body["contract_snapshot"] = contract.to_snapshot()
    body["evidence"]["contract_sha256"] = contract.sha256
    return body


def test_decided_rows_cannot_hide_missing_values_behind_sql_null(perf_api):
    client, h, pid, url = perf_api
    rid = record(client, h, perf_payload())["id"]
    contract = perf_payload()["contract_snapshot"]["contract_sha256"]
    case_sql = (
        "INSERT INTO perf_cases (project_id, source_record_id, contract_sha256, snapshot, snapshot_sha256, "
        "expected_behaviour_draft, state, decided_at, decided_by, decision_reason, expected_behaviour) "
        "VALUES (%s, %s, %s, '{}', repeat('0', 64), 'draft', %s, %s, %s, %s, %s)"
    )
    run_sql = (
        "INSERT INTO perf_runs (project_id, record_id, snapshot, snapshot_sha256, created_by, state, "
        "exit_code, result, residency_changed, vram_envelope_exceeded, finished_at) "
        "VALUES (%s, %s, '{}', repeat('0', 64), 'synthetic', %s, %s, %s, %s, %s, now())"
    )
    bad = [
        (case_sql, ("promoted", "now", None, "reason", "expected")),
        (case_sql, ("discarded", "now", "reviewer", None, None)),
        (case_sql, ("promoted", "now", "reviewer", "reason", None)),
        (case_sql, ("pending", None, "reviewer", None, None)),
        (run_sql, (rid, "passed", None, "{}", False, False)),
        (run_sql, (rid, "error", None, "{}", None, None)),
        (run_sql, (None, "regressed", 1, "{}", False, False)),
        # A pass or regression needs both reason streams evaluated; a pass has neither.
        (run_sql, (rid, "passed", 0, "{}", None, False)),
        (run_sql, (rid, "passed", 0, "{}", False, True)),
        (run_sql, (rid, "regressed", 1, "{}", True, None)),
    ]
    with psycopg.connect(url, autocommit=True) as conn:
        for sql_text, values in bad:
            args = (pid, rid, contract, *values) if sql_text is case_sql else (pid, *values)
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(sql_text, args)
        # Control: a complete decided row is accepted.
        conn.execute(run_sql, (pid, rid, "passed", 0, "{}", False, False))


def test_quality_writes_do_not_serialize_while_enrollment_and_quality_exclude_each_other(perf_api):
    _, _, _, url = perf_api
    trace_sql = "INSERT INTO traces (project_id, trace_id, payload_sha256, turn_count) VALUES (%s, %s, %s, 1)"
    enroll_sql = "INSERT INTO perf_projects (project_id) VALUES (%s)"
    quality, _ = make_project(url, "quality-concurrent")
    perf, _ = make_project(url, "perf-concurrent")
    with psycopg.connect(url) as a, psycopg.connect(url, autocommit=True) as b:
        b.execute("SET lock_timeout = '500ms'")
        with a.transaction():
            a.execute(trace_sql, (quality, "synthetic-a", b"\x00" * 32))
            b.execute(trace_sql, (quality, "synthetic-b", b"\x01" * 32))  # Unchanged quality concurrency.
            with pytest.raises(psycopg.errors.LockNotAvailable):
                b.execute(enroll_sql, (quality,))  # Waits for the uncommitted quality write.
        with pytest.raises(psycopg.errors.CheckViolation):
            b.execute(enroll_sql, (quality,))
        with a.transaction():
            a.execute(enroll_sql, (perf,))
            with pytest.raises(psycopg.errors.LockNotAvailable):
                b.execute(trace_sql, (perf, "synthetic-c", b"\x02" * 32))
        with pytest.raises(psycopg.errors.CheckViolation):
            b.execute(trace_sql, (perf, "synthetic-c", b"\x02" * 32))


def test_evidence_import_and_its_audit_commit_atomically(perf_api, monkeypatch):
    client, h, _, url = perf_api
    from ledger.api import performance

    original = performance._audit

    def failing(conn, ident, action, *args):
        if action == "decide":
            raise RuntimeError("SYNTHETIC audit failure")
        return original(conn, ident, action, *args)

    monkeypatch.setattr(performance, "_audit", failing)
    with pytest.raises(RuntimeError):
        client.post("/v1/perf/records", headers=h, json=perf_payload(propose=True))
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM perf_projects").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM perf_records").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM perf_cases").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM audit_log WHERE action LIKE 'perf.%'").fetchone()[0] == 0


def test_concurrent_identical_imports_store_one_record_and_one_audit_trail(db_url):
    from concurrent.futures import ThreadPoolExecutor

    import httpx
    from conftest import live_server

    from ledger.api.app import create_app
    from ledger.config import Settings

    _, key = make_project(db_url, "perf-race")
    body, headers = perf_payload(propose=True), {"Authorization": f"Bearer {key}"}
    app = create_app(Settings(database_url=db_url, cold_start_min_samples=0))
    with live_server(app) as url, ThreadPoolExecutor(4) as pool:
        responses = list(
            pool.map(
                lambda _: httpx.post(f"{url}/v1/perf/records", json=body, headers=headers, timeout=60),
                range(4),
            )
        )
    assert [r.status_code for r in responses] == [201] * 4
    assert len({r.json()["id"] for r in responses}) == 1
    assert sum("Idempotent-Replay" not in r.headers for r in responses) == 1
    with psycopg.connect(db_url) as conn:
        assert conn.execute("SELECT count(*) FROM perf_records").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM perf_cases").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM audit_log WHERE action = 'perf.record'").fetchone()[0] == 1


def test_scorer_version_drift_cannot_decide_a_frozen_run(perf_api, monkeypatch):
    client, h, _, _ = perf_api
    promoted(client, h)
    run = client.post("/v1/perf/runs", headers=h, json={}).json()
    from ledger.api import performance

    monkeypatch.setattr(
        performance,
        "SCORER_VERSIONS",
        {**performance.SCORER_VERSIONS, "perf_decode": "perf-decode-score/SYNTHETIC-v2"},
    )
    body = perf_payload(offset=1000)
    body["run_id"] = run["id"]
    got = record(client, h, body)
    assert got["decision"]["exit_code"] == 2 and "scorer_version_mismatch" in got["decision"]["reasons"]
    assert client.get(f"/v1/perf/runs/{run['id']}", headers=h).json()["state"] == "error"


def test_multiple_promoted_contracts_need_an_explicit_case_and_never_diff_across_contracts(perf_api):
    client, h, _, _ = perf_api
    first = promoted(client, h)
    second = record(
        client, h, other_contract(perf_payload(offset=500, propose=True), model_export_sha256="d" * 64)
    )
    response = client.post(
        f"/v1/perf/cases/{second['case_id']}/promote",
        headers=h,
        json={"expected_behaviour": "SYNTHETIC second contract", "reason": "CORRECTNESS ONLY"},
    )
    assert response.status_code == 200, response.text
    assert client.post("/v1/perf/runs", headers=h, json={}).status_code == 409
    runs = [
        client.post("/v1/perf/runs", headers=h, json={"case_id": cid}).json()
        for cid in (first, second["case_id"])
    ]
    assert [r["snapshot"]["case_id"] for r in runs] == [first, second["case_id"]]
    assert (
        client.get(f"/v1/perf/diff/{runs[0]['id']}/{runs[1]['id']}", headers=h).status_code == 409
    )  # Unfinished.
    for offset, run, rebind in ((1000, runs[0], False), (2000, runs[1], True)):
        body = perf_payload(offset=offset)
        if rebind:
            other_contract(body, model_export_sha256="d" * 64)
        body["run_id"] = run["id"]
        assert record(client, h, body)["decision"]["exit_code"] == 0
    assert client.get(f"/v1/perf/diff/{runs[0]['id']}/{runs[1]['id']}", headers=h).status_code == 409


def test_nonfinite_numbers_are_rejected_and_unbound_contracts_never_propose(perf_api):
    client, h, _, url = perf_api
    text = json.dumps(perf_payload())
    for token in ("NaN", "Infinity"):
        response = client.post(
            "/v1/perf/records",
            headers={**h, "Content-Type": "application/json"},
            content=text.replace('"eval_count": 200', f'"eval_count": {token}', 1),
        )
        assert response.status_code == 422
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM perf_records").fetchone()[0] == 0
    from ledger.perf_contract import PerfContract

    body = perf_payload(propose=True)
    body["contract_snapshot"] = PerfContract().to_snapshot()  # Registered defaults; no L8 bindings.
    body["evidence"]["contract_sha256"] = PerfContract().sha256
    response = client.post("/v1/perf/records", headers=h, json=body)  # No B, so no B provenance.
    assert response.status_code == 422 and "baseline" in response.text
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM perf_records").fetchone()[0] == 0
    body["propose"] = False
    del body["baseline_provenance"]
    got = record(client, h, body)
    assert got["decision"]["exit_code"] == 2 and "contract_unbound" in got["decision"]["reasons"]
    assert got["case_id"] is None and got["guard_results"]["checks"]["contract"]["passed"] is False


def test_malformed_timestamp_keeps_other_guard_results_and_comparisons_visible(perf_api):
    client, h, _, _ = perf_api
    body = perf_payload(propose=True)
    body["evidence"]["gpu"][5]["timestamp"] = "SYNTHETIC-not-a-time"
    got = record(client, h, body)
    assert got["decision"]["exit_code"] == 2 and got["case_id"] is None
    checks = got["guard_results"]["checks"]
    assert checks["ac"]["passed"] is True and checks["ram"]["passed"] is True
    assert checks["temperature"]["passed"] is None and got["guard_results"]["valid"] is False
    assert got["reason_signals"]["vram_envelope_exceeded"]["present"] is None  # Unknown, never False.
    rows = got["comparisons"]["memory"]
    assert len(rows) == len(body["evidence"]["gpu"]) and rows[5]["in_scope"] is None
    assert any(row["in_scope"] for row in rows) and got["comparisons"]["residency"]


@pytest.mark.parametrize("text", ["\x00", "\ud800"])
def test_unstorable_review_text_is_rejected_without_a_database_error(perf_api, text):
    client, h, _, _ = perf_api
    got = record(client, h, perf_payload(propose=True))
    response = client.post(
        f"/v1/perf/cases/{got['case_id']}/promote",
        headers={**h, "Content-Type": "application/json"},
        content=json.dumps({"reason": text, "expected_behaviour": "synthetic"}),
    )
    assert response.status_code == 422


def decided_run(client, headers):
    """A promoted case, a frozen run and the record that decided it (CORRECTNESS ONLY)."""
    cid = promoted(client, headers)
    run = client.post("/v1/perf/runs", headers=headers, json={}).json()
    body = perf_payload(offset=1000)
    body["run_id"] = run["id"]
    return cid, run["id"], record(client, headers, body)["id"]


def tamper(url, table, column, path, value, row_id):
    """An out-of-band edit (superuser, restore, disk) that bypasses the append-only triggers."""
    trigger = sql.Identifier(f"{table}_immutable")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("ALTER TABLE {} DISABLE TRIGGER {}").format(sql.Identifier(table), trigger))
        conn.execute(
            sql.SQL("UPDATE {t} SET {c} = jsonb_set({c}, %s, %s) WHERE id = %s").format(
                t=sql.Identifier(table), c=sql.Identifier(column)
            ),
            (path, Jsonb(value), row_id),
        )
        conn.execute(sql.SQL("ALTER TABLE {} ENABLE TRIGGER {}").format(sql.Identifier(table), trigger))


@pytest.mark.parametrize(
    "table,column,path,value",
    [
        ("perf_records", "payload", "{evidence,attempts,0,0,eval_count}", 999),
        ("perf_records", "analysis", "{decision,exit_code}", 1),
        ("perf_cases", "snapshot", "{contract_snapshot,contract,baseline_decode_tps}", 50.0),
        ("perf_runs", "snapshot", "{contract_snapshot,contract,baseline_decode_tps}", 50.0),
    ],
)
def test_stored_hashes_are_recomputed_on_every_read(perf_api, table, column, path, value):
    client, h, _, url = perf_api
    cid, run_id, rid = decided_run(client, h)
    target = {"perf_records": rid, "perf_cases": cid, "perf_runs": run_id}[table]
    tamper(url, table, column, path, value, target)
    reads = {
        "perf_records": [
            f"/v1/perf/records/{rid}",
            f"/v1/perf/runs/{run_id}",
            f"/v1/perf/diff/{run_id}/{run_id}",
        ],
        "perf_cases": [f"/v1/perf/cases/{cid}", "/v1/perf/cases?state=promoted", f"/v1/perf/runs/{run_id}"],
        "perf_runs": [f"/v1/perf/runs/{run_id}", f"/v1/perf/diff/{run_id}/{run_id}"],
    }[table]
    for read in reads:
        response = client.get(read, headers=h)
        assert response.status_code == 500 and "failed hash verification" in response.json()["detail"], read
    if table == "perf_cases":  # A tampered contract can never be frozen into a new run.
        assert client.post("/v1/perf/runs", headers=h, json={}).status_code == 500
        with psycopg.connect(url) as conn:
            assert conn.execute("SELECT count(*) FROM perf_runs").fetchone()[0] == 1


def test_a_tampered_frozen_run_cannot_decide_new_evidence(perf_api):
    client, h, _, url = perf_api
    promoted(client, h)
    run = client.post("/v1/perf/runs", headers=h, json={}).json()
    tamper(url, "perf_runs", "snapshot", "{contract_snapshot,contract,baseline_decode_tps}", 50.0, run["id"])
    body = perf_payload(offset=1000, rates=(90, 90, 90))  # Would pass against a lowered B.
    body["run_id"] = run["id"]
    response = client.post("/v1/perf/records", headers=h, json=body)
    assert response.status_code == 500 and "failed hash verification" in response.json()["detail"]
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM perf_records").fetchone()[0] == 1  # Only the baseline.
        assert (
            conn.execute("SELECT state FROM perf_runs WHERE id = %s", (run["id"],)).fetchone()[0] == "running"
        )


@pytest.mark.parametrize("value", [-0.0, 1e16])
def test_numbers_jsonb_cannot_store_exactly_are_refused_before_they_are_hashed(perf_api, value):
    # PostgreSQL jsonb stores -0.0 as 0.0 and 1e16 as an integer; read-time hashing would then fail.
    client, h, _, url = perf_api
    body = perf_payload()
    body["evidence"]["preload_memory_mib"] = value
    response = client.post("/v1/perf/records", headers=h, json=body)
    assert response.status_code == 422 and "losslessly" in response.json()["detail"]
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM perf_records").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM audit_log WHERE action LIKE 'perf.%'").fetchone()[0] == 0


def test_proposal_requires_b_provenance_bound_into_the_contract(perf_api):
    client, h, _, url = perf_api
    missing = perf_payload(propose=True)
    del missing["baseline_provenance"]
    unrequested = perf_payload()
    unrequested["baseline_provenance"] = baseline_provenance()
    wrong_median = perf_payload(propose=True, provenance=baseline_provenance((98.0, 99.0, 100.0)))
    unbound = perf_payload(propose=True)
    unbound["baseline_provenance"]["l8_manifest_sha256"] = "0" * 64  # Not the document the contract binds.
    sessions = baseline_provenance()
    sessions["runs"][2]["session"] = 1  # Three runs in session 1, one in session 2.
    wrong_sessions = perf_payload(propose=True, provenance=sessions)
    cases = [
        (missing, "baseline_provenance"),
        (unrequested, "propose"),
        (wrong_median, "median"),
        (unbound, "binding_reference"),
        (wrong_sessions, "session"),
    ]
    for body, needle in cases:
        response = client.post("/v1/perf/records", headers=h, json=body)
        assert response.status_code == 422 and needle in response.text, (needle, response.text)
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM perf_records").fetchone()[0] == 0

    cid = promoted(client, h)
    case = client.get(f"/v1/perf/cases/{cid}", headers=h).json()
    assert case["snapshot"]["baseline_provenance"] == baseline_provenance()
    digest = case["snapshot"]["baseline_provenance_sha256"]
    run = client.post("/v1/perf/runs", headers=h, json={}).json()
    assert run["snapshot"]["baseline_provenance_sha256"] == digest
    audit = client.get("/v1/audit", headers=h).json()["items"]
    assert [x["details"]["baseline_provenance_sha256"] for x in audit if x["action"] == "perf.promote"] == [
        digest
    ]


def test_duplicate_proposal_for_an_active_contract_is_refused_loudly(perf_api):
    client, h, _, url = perf_api
    first = record(client, h, perf_payload(propose=True))
    again = client.post("/v1/perf/records", headers=h, json=perf_payload(offset=500, propose=True))
    assert again.status_code == 409
    assert f"#{first['case_id']}" in again.json()["detail"] and "pending" in again.json()["detail"]
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM perf_records").fetchone()[0] == 1
    discarded = client.post(
        f"/v1/perf/cases/{first['case_id']}/discard", headers=h, json={"reason": "CORRECTNESS ONLY"}
    )
    assert discarded.status_code == 200
    second = record(client, h, perf_payload(offset=500, propose=True))
    assert second["case_id"] and second["case_id"] != first["case_id"]
    client.post(
        f"/v1/perf/cases/{second['case_id']}/promote",
        headers=h,
        json={"expected_behaviour": "SYNTHETIC contract", "reason": "CORRECTNESS ONLY"},
    )
    third = client.post("/v1/perf/records", headers=h, json=perf_payload(offset=600, propose=True))
    assert third.status_code == 409 and "promoted" in third.json()["detail"]
