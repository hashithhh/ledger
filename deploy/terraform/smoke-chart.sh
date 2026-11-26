#!/usr/bin/env bash
# Vault 4.13 evidence: install the chart from this checkout into namespace ledger-smoke on the local
# kind cluster (image built here and `kind load`ed), check health, save the output, uninstall.
# Usage (repo root, cluster up from ram-gate.sh): bash deploy/terraform/smoke-chart.sh
set -euo pipefail
root=$(git rev-parse --show-toplevel); cd "$root"
cluster=${CLUSTER:-ledger}; ns=ledger-smoke; ctx="kind-$cluster"
sha=$(git rev-parse HEAD); tag="smoke-$sha"
out="docs/results/deploy/d3-chart-smoke-$(date -u +%Y%m%dT%H%M%SZ).txt"

if pgrep -af "scripts/perf/|ledger.perf_host_linux|nvidia-smi pmon" >/dev/null; then
  echo "an L8 perf session is running; nothing done" >&2; exit 3
fi
docker build -q -t "ledger:$tag" .
kind load docker-image "ledger:$tag" --name "$cluster"
kubectl --context "$ctx" create namespace "$ns" --dry-run=client -o yaml | kubectl --context "$ctx" apply -f -
kubectl --context "$ctx" -n "$ns" create secret generic ledger-secrets \
  --from-literal=postgres-password="$(openssl rand -hex 24)" --dry-run=client -o yaml \
  | kubectl --context "$ctx" apply -f - >/dev/null
cleanup() {
  helm --kube-context "$ctx" uninstall ledger -n "$ns" --wait >/dev/null 2>&1 || true
  kubectl --context "$ctx" delete namespace "$ns" --wait=true >/dev/null 2>&1 || true
}
trap cleanup EXIT
helm --kube-context "$ctx" install ledger deploy/helm/ledger -n "$ns" --wait --timeout 8m \
  --set image.repository=ledger --set-string image.tag="$tag" --set image.pullPolicy=Never \
  --set secrets.existingSecret=ledger-secrets
{
  echo "# 4.13 chart smoke on the local kind cluster, commit $sha, $(date -u +%FT%TZ)"
  echo "kernel $(uname -r); $(lscpu | grep '^Model name:')"
  kubectl --context "$ctx" -n "$ns" get pods,svc -o wide
  echo
  echo "> helm test"
  helm --kube-context "$ctx" test ledger -n "$ns" --timeout 3m --logs
} >"$out" 2>&1
echo "done: $out (release and namespace removed on exit)"
