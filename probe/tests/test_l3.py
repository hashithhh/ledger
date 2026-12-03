"""P6 with the committed FAKE labels and a loopback judge."""

import hashlib
import json
import math

import l3
import pytest

from ledger.bench.fake_judge_server import start_judge_server


def test_l3_fixture(tmp_path):
    inputs = l3.ROOT / "tests/fixtures"
    labels = inputs / "FAKE_labels.jsonl"
    out = tmp_path / "result.jsonl"

    def reply(body):
        prompt = body["messages"][0]["content"]
        high = "FAKE-01" in prompt or "FAKE-03" in prompt
        if "addresses_every_part" in prompt:
            data = dict(
                addresses_every_part=high,
                directly_usable_without_further_work=high,
                required_tool_calls_made_and_used=None,
                claims_action_not_taken=False,
                states_so_clearly=None,
            )
        else:
            data = dict(score=1 if high else 0, rationale="fixture", low_confidence=False)
        return {"model": body["model"], "choices": [{"message": {"content": json.dumps(data)}}]}

    server = start_judge_server(reply)
    try:
        assert (
            l3.main(
                [
                    "--turns",
                    str(inputs / "FAKE_turns.jsonl"),
                    "--labels",
                    str(labels),
                    "--labels-sha256",
                    hashlib.sha256(labels.read_bytes()).hexdigest(),
                    "--seed",
                    "20261004",
                    "--out",
                    str(out),
                    "--fixture-url",
                    server.url,
                ]
            )
            == 0
        )
        assert server.calls == 8
    finally:
        server.stop()
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert rows[0]["fixture"] and rows[-1] == {"complete": True}
    tc, gr = [row["agreement"] for row in rows if "agreement" in row]
    rho = 1 / math.sqrt(3)
    assert tc["rho"] == pytest.approx(rho)
    assert tc["rho_fisher_95"] == pytest.approx(
        [math.tanh(math.atanh(rho) + d) for d in (-1.959964, 1.959964)]
    )
    assert tc["kappa"] == pytest.approx(0.5)
    assert tc["table_actual_rows_predicted_columns_fail_pass"] == [[1, 0], [1, 2]]
    assert gr["kappa"] == 1
