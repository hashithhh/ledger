"""Write a CI variant of deploy/argocd/ledger-app.yaml to stdout (used by CI job local-env).

Same chart path, sync policy and the `image.tag = $ARGOCD_APP_REVISION` parameter; differs only where
the CI cluster differs: the revision is the commit under test, the image is the one built in the job
and `kind load`ed (repository `ledger`, pullPolicy Never, no GHCR pull secret), and the namespace is
`ledger-gitops-ci`.
Usage: python deploy/argocd/ci_application.py <commit-sha>
"""

import sys
from pathlib import Path

import yaml

sha = sys.argv[1]
app = yaml.safe_load((Path(__file__).parent / "ledger-app.yaml").read_text(encoding="utf-8"))
app["metadata"]["name"] = "ledger-ci"
app["metadata"].pop("finalizers", None)
src = app["spec"]["source"]
src["targetRevision"] = sha
params = [p for p in src["helm"]["parameters"] if not p["name"].startswith("imagePullSecrets")]
params += [
    {"name": "image.repository", "value": "ledger"},
    {"name": "image.pullPolicy", "value": "Never"},
]
src["helm"]["parameters"] = params
app["spec"]["destination"]["namespace"] = "ledger-gitops-ci"
yaml.safe_dump(app, sys.stdout, sort_keys=False)
