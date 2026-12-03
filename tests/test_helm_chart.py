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


def test_argocd_application_deploys_this_chart_at_the_synced_commit():
    app = yaml.safe_load((ROOT / "deploy" / "argocd" / "ledger-app.yaml").read_text(encoding="utf-8"))
    src = app["spec"]["source"]
    assert (src["repoURL"], src["targetRevision"], src["path"]) == (
        "https://github.com/hashithhh/ledger.git",
        "deploy/layer",
        "deploy/helm/ledger",
    )
    params = {p["name"]: p["value"] for p in src["helm"]["parameters"]}
    assert params["image.tag"] == "$ARGOCD_APP_REVISION"  # the full SHA CI tags the image with
    values = yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))
    for name in params:  # every parameter names a real chart value
        assert name.split(".")[0].split("[")[0] in values, name
    auto = app["spec"]["syncPolicy"]["automated"]
    assert auto["prune"] is True and auto["selfHeal"] is True


def test_bundled_postgres_password_is_passed_to_libpq_outside_the_uri():
    # Substituting a raw password such as "test/a?b" into a URI changes its parsed host/database.
    template = (CHART / "templates/_helpers.tpl").read_text()
    assert "- name: PGPASSWORD" in template
    assert "$(LEDGER_DB_PASSWORD)" not in template
