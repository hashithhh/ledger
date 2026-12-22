"""API fake-pin rejection before database access; synthetic correctness inputs only."""

from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from perf_support import perf_payload

from ledger.api.deps import require_identity
from ledger.api.performance import RecordBody, router
from ledger.auth import Identity
from ledger.perf_contract import PerfContract
from ledger.perf_fake import FAKE_DIGEST, FAKE_MARK


@pytest.mark.parametrize(
    "changes",
    [
        {"ollama_version": FAKE_MARK},
        {"model_digest": FAKE_DIGEST},
        {"ollama_version": FAKE_MARK, "model_digest": FAKE_DIGEST},
    ],
)
@pytest.mark.parametrize("source", ["owner", "correctness"])
def test_api_refuses_each_fixed_fake_pin_without_database_access(changes, source):
    payload = perf_payload()
    contract = replace(PerfContract.from_snapshot(payload["contract_snapshot"]), **changes)
    payload |= {
        "contract_snapshot": contract.to_snapshot(),
        "evidence": payload["evidence"] | {"contract_sha256": contract.sha256},
        "source": source,
    }
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_identity] = lambda: Identity(1, 1, "perf", "tester", False)
    # No pool is installed. If validation permits this request, endpoint execution fails.
    with TestClient(app) as client:
        response = client.post("/v1/perf/records", json=payload)
    assert response.status_code == 422
    assert "fixed fake-server pins" in response.text


def test_api_only_synthetic_fixture_retains_core_and_provenance_checks():
    from test_perf_runners import importable

    from ledger.perf_evidence import analyze_document, baseline_provenance_issues

    payload = importable(perf_payload(propose=True))
    RecordBody.model_validate(payload)
    contract = PerfContract.from_snapshot(payload["contract_snapshot"])
    assert not baseline_provenance_issues(payload["baseline_provenance"], contract)
    decision, _, _, _ = analyze_document(payload["contract_snapshot"], payload["evidence"])
    assert decision["exit_code"] == 0
