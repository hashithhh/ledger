# Local environment (vault 4.18 + 4.13)

Terraform for the owner's laptop only: one kind cluster, namespaces `ledger`, `argocd`, `monitoring`,
the Ledger Secret (generated Postgres password), Argo CD, and a small Prometheus + Grafana. No cloud
provider. Versions and their sources are in `versions.tf` and `variables.tf`.

State (`terraform.tfstate`) holds the generated passwords: it is git-ignored and the scripts keep it
mode 600.

| Variable | Default | Stage |
|---|---|---|
| (always) | | kind cluster, namespaces, `ledger-secrets` |
| `enable_argocd` | false | Argo CD (argo/argo-cd 10.20.0 = v3.6.3) |
| `enable_monitoring` | false | Prometheus server + Grafana (dashboard sidecar on) |
| `enable_gitops` | false | Argo CD repo credentials, GHCR pull secret, the Ledger Application (`deploy/argocd/ledger-app.yaml`) |

`enable_gitops` reads two token files by path (never values on a command line):
`~/.config/ledger/argocd-repo.token` (fine-grained PAT, this repo, Contents read-only) and
`~/.config/ledger/ghcr-pull.token` (classic PAT, `read:packages`), both mode 600.

## Owner runs, in order

Before each: no L8 session running (both scripts refuse while one is).

1. RAM gate (4.18): `bash deploy/terraform/ram-gate.sh` applies cluster -> Argo CD -> monitoring,
   recording `free -m` and `docker stats` after each, and stops before any stage that would start with
   less than 3 GiB available. Output: `docs/results/deploy/ram-gate-<UTC>.txt`.
2. Chart on the cluster (4.13): `bash deploy/terraform/smoke-chart.sh`. Output:
   `docs/results/deploy/d3-chart-smoke-<UTC>.txt`; the release and namespace are removed on exit.
3. GitOps (4.14), after the token files exist and CI has published an image for `deploy/layer`:
   `cd deploy/terraform && terraform apply -var enable_argocd=true -var enable_monitoring=true -var enable_gitops=true`
   (drop `enable_monitoring` if the RAM gate stopped before it).
4. Before an L8 session: `bash scratchpad/cluster-down.sh` (or `terraform destroy`), then stop Docker.

The CI job `local-env` applies the same configuration on a GitHub runner and installs the chart into
it; that proves the code, not the laptop's memory.
