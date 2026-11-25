#!/usr/bin/env bash
# O2 (4.17 on the laptop): is the worker's heartbeat scraped by Prometheus, and advancing?
# Installs the chart into namespace ledger-scrape (image built from this checkout and kind-loaded,
# as deploy/terraform/smoke-chart.sh does), queries Prometheus through a port-forward, removes the
# release and the namespace on exit. Usage (repo root): bash scripts/k8s/worker-scrape.sh
set -euo pipefail
root=$(git rev-parse --show-toplevel); cd "$root"
cluster=${CLUSTER:-ledger}; ns=ledger-scrape; ctx="kind-$cluster"
sha=$(git rev-parse HEAD); tag="smoke-$sha"
out="docs/results/deploy/d3-laptop-worker-scrape-$(date -u +%Y%m%dT%H%M%SZ).txt"

if pgrep -af "[s]cripts/perf/|[l]edger.perf_host_linux|[n]vidia-smi pmon" >/dev/null; then
  echo "an L8 perf session is running; nothing done" >&2; exit 3
fi
if kubectl --context "$ctx" get namespace "$ns" >/dev/null 2>&1; then
  echo "namespace $ns already exists; nothing done" >&2; exit 4
fi
pf=""
cleanup() {
  [ -n "$pf" ] && kill "$pf" 2>/dev/null || true
  helm --kube-context "$ctx" uninstall ledger -n "$ns" --wait >/dev/null 2>&1 || true
  kubectl --context "$ctx" delete namespace "$ns" --wait=true >/dev/null 2>&1 || true
}
trap cleanup EXIT

{
  echo "# O2 worker heartbeat scrape on the laptop, commit $sha, $(date -u +%FT%TZ)"
  lscpu | grep -E '^(Model name|CPU\(s\)):'; echo "kernel $(uname -r)"; free -m; echo
} >"$out"
docker build -q -t "ledger:$tag" . >/dev/null
kind load docker-image "ledger:$tag" --name "$cluster" >/dev/null
kubectl --context "$ctx" create namespace "$ns" >/dev/null
kubectl --context "$ctx" -n "$ns" create secret generic ledger-secrets \
  --from-literal=postgres-password="$(openssl rand -hex 24)" >/dev/null
helm --kube-context "$ctx" install ledger deploy/helm/ledger -n "$ns" --wait --timeout 8m \
  --set image.repository=ledger --set-string image.tag="$tag" --set image.pullPolicy=Never \
  --set secrets.existingSecret=ledger-secrets >/dev/null
ready=$(date -u +%FT%TZ)
# Only this run's worker pod: a [5m] range can still hold an earlier install's series in $ns.
wpod=$(kubectl --context "$ctx" -n "$ns" get pods -l app.kubernetes.io/component=worker -o jsonpath='{.items[0].metadata.name}')
q="ledger_worker_heartbeat_timestamp_seconds{namespace=\"$ns\",pod=\"$wpod\"}"
{ echo "helm install --wait returned at $ready"; kubectl --context "$ctx" -n "$ns" get pods -o wide; echo; } >>"$out"

kubectl --context "$ctx" -n monitoring port-forward svc/prometheus-server 19090:80 >/dev/null 2>&1 & pf=$!
sleep 3
query() { curl -sS --max-time 10 -G http://127.0.0.1:19090/api/v1/query --data-urlencode "query=$q"; }
# prints "<sample unix time> <value>" of the first series, or nothing
parse() { python3 -c 'import json,sys
r=json.load(sys.stdin)["data"]["result"]
print(r[0]["value"][0], r[0]["value"][1]) if r else None'; }

echo "> query: $q (every 10 s; first sample within 180 s, second within 180 s more)" >>"$out"
first=""; end=$((SECONDS + 180))
while [ $SECONDS -lt $end ]; do
  resp=$(query 2>&1 || true); echo "$(date -u +%FT%TZ) $resp" >>"$out"
  first=$(printf '%s' "$resp" | parse 2>>"$out" || true); [ -n "$first" ] && break; sleep 10
done
second=""; ok_gap=no; ok_adv=no
# Phase 2: the raw scraped samples (range selector), until two of them are >= 30 s apart.
rq="${q}[5m]"
echo "> range query: $rq (every 10 s, at most 180 s)" >>"$out"
if [ -n "$first" ]; then
  end=$((SECONDS + 180))
  while [ $SECONDS -lt $end ]; do
    sleep 10
    resp=$(curl -sS --max-time 10 -G http://127.0.0.1:19090/api/v1/query --data-urlencode "query=$rq" 2>&1 || true)
    echo "$(date -u +%FT%TZ) $resp" >>"$out"
    verdict=$(printf '%s' "$resp" | python3 -c 'import json,sys
r=json.load(sys.stdin)["data"]["result"]
v=r[0]["values"] if r else []
if len(v) >= 2 and float(v[-1][0]) - float(v[0][0]) >= 30:
    a = ("no", "yes")[float(v[-1][1]) > float(v[0][1])]
    print(v[0][0], v[0][1], v[-1][0], v[-1][1], a)' 2>>"$out" || true)
    if [ -n "$verdict" ]; then
      read -r t1 v1 t2 v2 adv <<<"$verdict"; first="$t1 $v1"; second="$t2 $v2"; ok_gap=yes; ok_adv=$adv; break
    fi
  done
fi
{
  echo
  echo "first scraped sample (scrape time, heartbeat): ${first:-<none>}"
  echo "last scraped sample (scrape time, heartbeat): ${second:-<none>}"
  echo "series present: $([ -n "$first" ] && echo yes || echo no)"
  echo "two samples >= 30 s apart: $ok_gap"
  echo "heartbeat advanced between them: $ok_adv"
  echo
  free -m
} >>"$out"
echo "done: $out (release and namespace removed on exit)"
