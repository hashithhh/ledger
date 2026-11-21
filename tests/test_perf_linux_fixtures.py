"""CORRECTNESS ONLY: the Linux fixture directory is a byte-identical copy of owner evidence.

Amendment 5 section 9 item 6. No sampler, nvidia-smi or Ollama call; files are read as text.
"""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures" / "perf" / "linux-20261111"
EVIDENCE = ROOT / "docs" / "results" / "evidence" / "linux-probe-20261111"
ARMS = ("loaded-20261111T210500", "loaded-20261111T212811")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_fixture_files_match_their_recorded_hashes_and_nothing_is_unlisted():
    recorded = json.loads((FIXTURES / "sha256.json").read_text(encoding="utf-8"))
    present = {
        p.relative_to(FIXTURES).as_posix()
        for p in FIXTURES.rglob("*")
        if p.is_file() and p.parent != FIXTURES
    }
    assert present == set(recorded) and len(recorded) == 26
    assert {name.split("/")[0] for name in recorded} == set(ARMS)
    for name, digest in recorded.items():
        assert sha256(FIXTURES / name) == digest, name


def test_fixture_files_equal_the_tracked_evidence_and_its_own_checksum_lists():
    recorded = json.loads((FIXTURES / "sha256.json").read_text(encoding="utf-8"))
    for arm in ARMS:
        sums = {}
        for line in (EVIDENCE / arm / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ./", 1)
            sums[name] = digest
        for name, digest in recorded.items():
            if name.startswith(arm + "/"):
                assert sha256(EVIDENCE / name) == digest, name
                assert sums[name.split("/", 1)[1]] == digest, name


def test_frozen_windows_fixture_directory_is_untouched():
    frozen = FIXTURES.parent / "owner-20261016"
    recorded = json.loads((frozen / "sha256.json").read_text(encoding="utf-8"))
    for name, digest in recorded.items():
        assert sha256(frozen / name) == digest, name
