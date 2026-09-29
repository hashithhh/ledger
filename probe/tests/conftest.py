"""Test fixtures. Every test works in pytest's tmp_path; nothing touches probe/data/."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
import yaml

PROBE = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(PROBE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ledger_judge_probe as probe  # noqa: E402
from fake_judge import FakeJudge  # noqa: E402

FAKE_KEY_ENV = "LEDGER_PROBE_FAKE_KEY"
# Stands in for the owner's LABELING.md. Deliberately contentless: tests only
# need the file to exist, name both fields, and carry no placeholder marker.
FAKE_LABELING = "# FAKE test fixture\n\n## task_completed\nFAKE.\n\n## grounded\nFAKE.\n"


def fake_config(**overrides) -> dict:
    cfg = {
        "shipping_temperature": 0.7,
        "agent_model": "fake-agent-model",
        "labeller": "owner",
        "runs": {"condition_a": 10, "condition_b_per_paraphrase": 4},
        "max_tokens": 256,
        "timeout_s": 5,
        "judges": [
            {"name": "local", "base_url": "http://fake-local/v1", "model": "fake-local-model",
             "api_key_env": None, "extra_body": {}, "constrained_decoding": "none",
             "price_per_1m_input_usd": None, "price_per_1m_output_usd": None,
             "min_interval_s": 0, "vram_probe": False, "model_size_mib": None},
            {"name": "api", "base_url": "http://fake-api/v1", "model": "fake-api-model",
             "api_key_env": FAKE_KEY_ENV, "extra_body": {}, "constrained_decoding": "none",
             "price_per_1m_input_usd": 1.0, "price_per_1m_output_usd": 2.0,
             "min_interval_s": 0, "vram_probe": False, "model_size_mib": None},
        ],
    }
    cfg.update(overrides)
    return cfg


def write_config(root: Path, cfg: dict) -> None:
    (root / "config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")


@pytest.fixture
def root(tmp_path, monkeypatch) -> Path:
    """A complete probe directory in tmp_path: real prompts + thresholds, FAKE data."""
    r = tmp_path / "probe"
    assert r.resolve() != PROBE  # fake data must never land in the real probe dir
    shutil.copytree(PROBE / "prompts", r / "prompts")
    th = yaml.safe_load((PROBE / "thresholds.yaml").read_text(encoding="utf-8"))
    th["agreement"]["bootstrap_resamples"] = 300  # speed; the real file keeps its value
    (r / "thresholds.yaml").write_text(yaml.safe_dump(th, sort_keys=False), encoding="utf-8")
    (r / "data").mkdir()
    shutil.copy(FIXTURES / "FAKE_turns.jsonl", r / "data" / "turns.jsonl")
    shutil.copy(FIXTURES / "FAKE_labels.jsonl", r / "data" / "labels.jsonl")
    (r / "LABELING.md").write_text(FAKE_LABELING, encoding="utf-8")
    write_config(r, fake_config())
    monkeypatch.setenv(FAKE_KEY_ENV, "fake-secret-value")
    monkeypatch.setattr(probe, "_sleep", lambda s: None)
    return r


@pytest.fixture
def judge() -> FakeJudge:
    return FakeJudge()


def n_planned(root: Path) -> int:
    cfg = yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8"))
    turns = probe.read_jsonl(root / "data" / "turns.jsonl")
    return len(list(probe.plan_keys(turns, cfg, [j["name"] for j in cfg["judges"]])))
