"""Static checks on the Helm chart (vault 4.12). The chart is rendered and installed in CI (job
`helm-chart`); these tests keep the repo-level invariants visible to the Python suite too."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "deploy" / "helm" / "ledger"


def test_bundled_dashboard_is_the_repo_dashboard():
    bundled = (CHART / "dashboards" / "ledger-operational.json").read_bytes()
    assert bundled == (ROOT / "deploy" / "grafana" / "ledger-operational.json").read_bytes()


def test_no_default_image_tag_and_no_generated_secret():
    values = yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))
    assert values["image"]["tag"] == ""  # rendering must fail until a tag (a git SHA) is given
    assert values["secrets"]["existingSecret"] == ""
    templates = "".join(
        p.read_text(encoding="utf-8") for p in (CHART / "templates").rglob("*") if p.is_file()
    )
    # Under Argo CD `lookup` renders empty and rand* changes on every render: a generated secret
    # would rotate on each sync. The chart takes every secret from an existing Secret.
    generators = r"\b(lookup|randAlpha|randAlphaNum|randAscii|randNumeric|genPrivateKey)\b"
    assert not re.search(generators, templates)
    assert "kind: Secret" not in templates


def test_rollouts_never_drop_serving_pods():
    for name in ("api-deployment.yaml", "worker-deployment.yaml"):
        text = (CHART / "templates" / name).read_text(encoding="utf-8")
        assert "maxUnavailable: 0" in text, name
