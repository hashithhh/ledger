"""Invented CORRECTNESS ONLY evidence; no fixtures used as expected values, no I/O."""

import hashlib
from dataclasses import asdict

from ledger.perf_contract import MemoryInterval, PerfContract, Residency
from ledger.perf_evidence import BASELINE_BINDING_PREFIX, document_sha256
from ledger.perf_gate import DecodeRecord, GpuSample, Hardware, HostSample, ResidencySample, RunEvidence


def baseline_provenance(rates=(99.0, 100.0, 101.0)):
    """Invented 5x2 L8 structure whose registered median is the SYNTHETIC B of 100."""
    return {
        "method": "median_of_30_l8_attempt_rates",
        "registration_commit": "5892565",
        "l8_manifest_sha256": hashlib.sha256(b"SYNTHETIC-l8-manifest").hexdigest(),
        "runs": [
            {
                "session": 1 + i // 2,
                "evidence_sha256": hashlib.sha256(f"SYNTHETIC-l8-run-{i}".encode()).hexdigest(),
                "attempt_rates": list(rates),
            }
            for i in range(10)
        ],
    }


def perf_payload(*, offset=0, rates=(100, 100, 100), propose=False, provenance=None):
    provenance = baseline_provenance() if provenance is None else provenance
    contract = PerfContract.windows(
        expected_residency=Residency("SYNTHETIC-GPU", "SYNTHETIC-SIZE"),
        loaded_memory_interval=MemoryInterval(900, 1100),
        baseline_decode_tps=100,
        model_export_sha256="a" * 64,
        client_config_sha256="b" * 64,
        power_settings_sha256="c" * 64,
        performance_mode="SYNTHETIC-MODE",
        process_allowlist=("synthetic-server",),
        cuda_guard_reference="SYNTHETIC-qualification",
        binding_reference=BASELINE_BINDING_PREFIX + document_sha256(provenance),
    )
    warmup = tuple(
        DecodeRecord(f"w{i}", 350, 3_500_000_000, offset + 11 + i * 7, offset + 18 + i * 7, phase="warmup")
        for i in range(13)
    )
    attempts = tuple(
        tuple(
            DecodeRecord(
                f"a{a + 1}-p{j + 1:02d}",
                int(rates[a] * 2),
                2_000_000_000,
                offset + 102 + (a * 12 + j) * 2,
                offset + 104 + (a * 12 + j) * 2,
            )
            for j in range(12)
        )
        for a in range(3)
    )
    gpu = tuple(
        GpuSample(
            offset + t / 4,
            "P8" if t < 40 else "P0",
            210 if t < 40 else 2600,
            405 if t < 40 else 8201,
            35 if t < 40 else 50,
            1 if t < 40 else 4,
            0 if t < 40 else 90,
            512 if t < 40 else 1000,
        )
        for t in range(697)
    )
    host = tuple(
        HostSample(offset + t, True, contract.power_scheme_guid, "c" * 64, 4, ("synthetic-server",), (), True)
        for t in range(175)
    )
    evidence = RunEvidence(
        contract.sha256,
        Hardware(contract.gpu_name, contract.driver_version, 6141, 60, 75, "SYNTHETIC-MODE"),
        offset,
        offset + 174,
        offset + 10,
        offset + 11,
        True,
        512,
        True,
        warmup,
        attempts,
        gpu,
        host,
        tuple(ResidencySample(offset + t, "SYNTHETIC-GPU", "SYNTHETIC-SIZE") for t in range(11, 175)),
    )
    payload = {
        "contract_snapshot": contract.to_snapshot(),
        "evidence": asdict(evidence),
        "artifacts": [{"uri": "correctness://invented/raw", "sha256": "f" * 64}],
        "source": "correctness",
        "propose": propose,
        "request_records": [],
    }
    if propose:
        payload["baseline_provenance"] = provenance
    return payload
