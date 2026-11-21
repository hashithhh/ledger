"""Registered prefill behavior on virtual time/transport only, no real inference or sockets."""

import json
from datetime import datetime

import httpx
import pytest

from ledger import perf_prefill
from ledger.perf_fake import ZONE, Scenario, VirtualEnv, fake_contract
from ledger.perf_preflight import fake_checklist
from ledger.perf_protocol import manifest_sha256


def test_registered_prompts_match_exact_bytes_hash_and_warmup_ids():
    contract = fake_contract()
    measured, warmup = perf_prefill.prefill_prompts(contract)
    assert len(json.dumps(measured, ensure_ascii=True, separators=(",", ":")).encode()) == 61761
    assert manifest_sha256(measured) == contract.prefill_manifest_sha256
    assert [x["id"] for x in measured] == [f"L{i}" for i in range(1, 6)]
    assert [x["id"] for x in warmup] == [f"W{i:02d}" for i in range(1, 11)]
    assert all(not x["prompt"].endswith("\n") and x["prompt"].endswith(". ") for x in measured + warmup)


@pytest.mark.parametrize("cached", [None, -1, 101, True])
def test_prefill_missing_or_out_of_range_cached_count_is_unavailable(cached):
    result = perf_prefill.fresh_result(
        {"prompt_eval_count": 100, "prompt_eval_cached_count": cached, "prompt_eval_duration": 1_000_000_000}
    )
    assert result["fresh_token_rate"] is None and result["rate_status"] == "UNAVAILABLE"
    assert result["rate_label"] == "UNVERIFIED"


def test_prefill_zero_fresh_is_na_and_positive_rate_subtracts_cache():
    row = {"prompt_eval_count": 100, "prompt_eval_cached_count": 100, "prompt_eval_duration": 1_000_000_000}
    assert perf_prefill.fresh_result(row)["rate_status"] == "N/A"
    result = perf_prefill.fresh_result(row | {"prompt_eval_cached_count": 25})
    assert result["fresh_token_rate"] == 75 and result["cache_fraction"] == 0.25
    assert perf_prefill.fresh_result(row | {"prompt_eval_duration": 0})["fresh_token_rate"] is None
    assert (
        perf_prefill.fresh_result(row | {"prompt_eval_count": 0, "prompt_eval_cached_count": 0})[
            "rate_status"
        ]
        == "N/A"
    )


@pytest.mark.parametrize(
    "cached,status,count", [(0, "COMPLETE", 3), (None, "INCOMPLETE", 10), (2000, "INCOMPLETE", 10)]
)
def test_prefill_separate_wake_then_first_three_or_failed_warmup(cached, status, count):
    contract = fake_contract()
    start = datetime(2026, 11, 1, tzinfo=ZONE)
    virtual = VirtualEnv(contract, Scenario(prefill_cached_count=cached), utc_start=start, boot_time=start)
    result = perf_prefill.run_prefill(
        virtual.environment(contract, fake_checklist(contract, rebooted=True), None)
    )
    report = result["report"]
    assert report["status"] == status, report["issues"]
    assert len(report["warmup"]) == count
    assert len(report["measured"]) == (5 if status == "COMPLETE" else 0)
    assert all(
        x["request"]["options"]["num_predict"] == 40 and x["rate_label"] == "UNVERIFIED"
        for x in report["warmup"]
    )
    preparation = result["preparation"]
    assert preparation["warmup"]["stable"] is True
    assert preparation["marks"]["monitor_end"] > preparation["marks"]["cold_completed_at"] + 90
    assert "decision" not in result and "record" not in result and virtual.scored == 0


@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_prefill_prompt_file_refused_before_any_request(tmp_path, monkeypatch, damage):
    path = tmp_path / "prompts.json"
    if damage == "changed":
        data = json.loads(perf_prefill.PROMPTS.read_text())
        data["instruction"] += "changed"
        path.write_text(json.dumps(data))
    monkeypatch.setattr(perf_prefill, "PROMPTS", path)
    with pytest.raises((OSError, ValueError)):
        perf_prefill.prefill_prompts(fake_contract())


def test_prefill_missing_duplicate_or_foreign_coverage_is_separate():
    doc = {
        "fake": True,
        "decode_contract_sha256": "a" * 64,
        "report": {"status": "COMPLETE", "measured": [0] * 5},
    }
    entry = {"file": "L8-session1-stamp/prefill.json", "sha256": "b" * 64, "doc": doc}
    coverage = perf_prefill.prefill_coverage([entry], "a" * 64, fake=True)
    assert coverage[0]["status"] == "COMPLETE" and all(x["status"] == "INCOMPLETE" for x in coverage[1:])
    assert perf_prefill.prefill_coverage([entry, entry], "a" * 64, fake=True)[0]["status"] == "INCOMPLETE"
    assert perf_prefill.prefill_coverage([entry], "c" * 64, fake=True)[0]["status"] == "INCOMPLETE"


def test_nonzero_fresh_rate_that_cannot_be_represented_is_unavailable_not_fully_cached():
    result = perf_prefill.fresh_result(
        {"prompt_eval_count": 100, "prompt_eval_cached_count": 0, "prompt_eval_duration": 10**1000}
    )
    assert result["fresh_token_rate"] is None and result["rate_status"] == "UNAVAILABLE"


def test_prefill_warmup_that_never_meets_five_percent_rule_is_incomplete():
    contract = fake_contract()
    start = datetime(2026, 11, 1, tzinfo=ZONE)
    virtual = VirtualEnv(contract, Scenario(), utc_start=start, boot_time=start)
    original = virtual.handler
    counter = [0]

    def handler(request):
        response = original(request)
        if request.url.path != "/api/generate" or not json.loads(request.content).get(
            "prompt", ""
        ).startswith("W"):
            return response
        counter[0] += 1
        rows = [json.loads(line) for line in b"".join(response.stream).splitlines()]
        rows[-1]["prompt_eval_duration"] = 20_000_000 if counter[0] % 2 else 40_000_000
        return httpx.Response(
            200, stream=httpx.ByteStream(b"".join(json.dumps(r).encode() + b"\n" for r in rows))
        )

    virtual.handler = handler
    result = perf_prefill.run_prefill(
        virtual.environment(contract, fake_checklist(contract, rebooted=True), None)
    )
    assert result["report"]["status"] == "INCOMPLETE"
    assert len(result["report"]["warmup"]) == 10 and result["report"]["measured"] == []
    assert "prefill_warmup_incomplete" in result["report"]["issues"]
