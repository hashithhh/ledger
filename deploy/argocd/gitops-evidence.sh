#!/usr/bin/env bash
# Vault 4.14 evidence, after the owner merges a PR into deploy/layer and CI publishes its image.
# Records: merge SHA, CI run + publish-image result, Application sync revision and health, the image
# of the running API pod, timestamps, and the field managers of everything in namespace `ledger`.
# 4.14 is DONE only if sync revision == merge SHA == the API pod's image tag, and no manager other than
# Argo CD wrote to namespace `ledger` after the Application was created.
# Usage (repo root): bash deploy/argocd/gitops-evidence.sh
set -euo pipefail
ctx=${CTX:-kind-ledger}
out="docs/results/deploy/d4-gitops-$(date -u +%Y%m%dT%H%M%SZ).txt"
git fetch -q origin deploy/layer
merge=$(git rev-parse FETCH_HEAD)
k() { kubectl --context "$ctx" "$@"; }
{
  echo "# 4.14 GitOps evidence, $(date -u +%FT%TZ)"
  echo "deploy/layer head (merge): $merge  committed $(git show -s --format=%cI "$merge")"
  echo
  echo "## CI for that commit"
  gh run list --branch deploy/layer --commit "$merge" --json databaseId,url,conclusion,createdAt,updatedAt 2>&1
  for id in $(gh run list --branch deploy/layer --commit "$merge" --json databaseId -q '.[].databaseId' 2>/dev/null); do
    gh run view "$id" --json jobs -q '.jobs[] | select(.name=="publish-image") | [.name,.conclusion,.completedAt] | @tsv'
  done
  echo
  echo "## Argo CD Application"
  k -n argocd get application ledger -o jsonpath='sync.revision={.status.sync.revision}{"\n"}sync.status={.status.sync.status}{"\n"}health={.status.health.status}{"\n"}operation.finishedAt={.status.operationState.finishedAt}{"\n"}created={.metadata.creationTimestamp}{"\n"}'
  echo
  echo "## Running API pod image"
  k -n ledger get pods -l app.kubernetes.io/component=api -o jsonpath='{range .items[*]}{.metadata.name} {.spec.containers[0].image} started={.status.startTime}{"\n"}{end}'
  echo
  echo "## Field managers in namespace ledger (anything but Argo CD's controller is a manual write)"
  k -n ledger get deploy,sts,svc,cm,secret,job -o json --show-managed-fields | python3 "$(dirname "$0")/field_managers.py"
  echo
  rev=$(k -n argocd get application ledger -o jsonpath='{.status.sync.revision}')
  img=$(k -n ledger get pods -l app.kubernetes.io/component=api -o jsonpath='{.items[0].spec.containers[0].image}')
  echo "## Verdict inputs"
  echo "sync revision == merge SHA: $([ "$rev" = "$merge" ] && echo yes || echo NO)"
  echo "API image tag == merge SHA: $([ "${img##*:}" = "$merge" ] && echo yes || echo NO)"
} | tee "$out"
echo "saved: $out"
