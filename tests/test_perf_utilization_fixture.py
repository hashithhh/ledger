"""Owner capture parsing only: no GPU/process or performance measurement."""

import hashlib
import json
from pathlib import Path

from ledger.perf_contract import PerfContract
from ledger.perf_telemetry import parse_gpu_csv

ROOT = Path(__file__).parent / "fixtures" / "perf" / "owner-20261016"


def test_owner_utilization_csv_uses_the_captured_column_order_and_repeated_headers():
    raw = (ROOT / "nvidia-smi-query-with-util.csv").read_bytes()
    manifest = json.loads((ROOT / "sha256.json").read_text())
    digest = hashlib.sha256(raw).hexdigest()
    assert manifest["nvidia-smi-query-with-util.csv"] == digest
    assert digest in (ROOT / "README.md").read_text()
    rows = parse_gpu_csv(raw.decode("utf-8"))
    assert len(rows) == 6
    assert [r.utilization_pct for r in rows] == [38, 6, 0, 0, 0, 0]
    assert all(r.throttle_bits == 1 and r.memory_used_mib == 1888 for r in rows)
    assert all(not r.issues for r in rows)
    assert rows[0].raw["utilization.gpu [%]"] == "38 %"
    assert PerfContract().loaded_memory_interval is None
