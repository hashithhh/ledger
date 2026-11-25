#!/usr/bin/env bash
# O3 (vault 4.16): Ledger's OpenTelemetry traces against a real collector (Jaeger all-in-one).
# Namespace ledger-otel: Jaeger 2.23.0 (OTLP HTTP 4318, in-memory storage) + the Ledger chart with
# OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger.ledger-otel.svc:4318 (image built from this checkout and
# kind-loaded, as deploy/terraform/smoke-chart.sh does). A project and key are made with
# `ledger-entrypoint admin` (the key is held in a variable and sent over stdin, never printed);
# a few SYNTHETIC traces are ingested with the existing harness (python -m ledger.bench.load, run
# inside the API pod) and scored by the worker; then the Jaeger query API is read.
# Everything in the namespace is removed on exit. Usage (repo root): bash scripts/k8s/otel-collector.sh
set -euo pipefail
root=$(git rev-parse --show-toplevel); cd "$root"
cluster=${CLUSTER:-ledger}; ns=ledger-otel; ctx="kind-$cluster"
sha=$(git rev-parse HEAD); tag="smoke-$sha"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
out="docs/results/deploy/d1-otel-collector-$stamp.txt"
raw="docs/results/deploy/d1-otel-collector-$stamp.json"
jaeger_image="jaegertracing/jaeger:2.23.0@sha256:3823829974ccfc2485d2e48b165579091f32295022ae80ca49704e2f4834116e"
k() { kubectl --context "$ctx" -n "$ns" "$@"; }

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
  echo "# O3 OpenTelemetry against Jaeger on the laptop, commit $sha, $(date -u +%FT%TZ)"
  lscpu | grep -E '^(Model name|CPU\(s\)):'; echo "kernel $(uname -r)"; free -m; echo
  echo "Jaeger image: $jaeger_image"
} >"$out"

docker build -q -t "ledger:$tag" . >/dev/null
kind load docker-image "ledger:$tag" --name "$cluster" >/dev/null
kubectl --context "$ctx" create namespace "$ns" >/dev/null

k apply -f - >/dev/null <<EOF
apiVersion: apps/v1
kind: Deployment
metadata: {name: jaeger}
spec:
  replicas: 1
  selector: {matchLabels: {app: jaeger}}
  template:
    metadata: {labels: {app: jaeger}}
    spec:
      containers:
        - name: jaeger
          image: $jaeger_image
          env: [{name: JAEGER_LISTEN_HOST, value: "0.0.0.0"}]
          ports:
            - {name: otlp-http, containerPort: 4318}
            - {name: query, containerPort: 16686}
          resources: {requests: {cpu: 50m, memory: 128Mi}, limits: {memory: 512Mi}}
---
apiVersion: v1
kind: Service
metadata: {name: jaeger}
spec:
  selector: {app: jaeger}
  ports:
    - {name: otlp-http, port: 4318, targetPort: 4318}
    - {name: query, port: 16686, targetPort: 16686}
EOF
k rollout status deploy/jaeger --timeout 3m >/dev/null

k create secret generic ledger-secrets --from-literal=postgres-password="$(openssl rand -hex 24)" >/dev/null
helm --kube-context "$ctx" install ledger deploy/helm/ledger -n "$ns" --wait --timeout 8m \
  --set image.repository=ledger --set-string image.tag="$tag" --set image.pullPolicy=Never \
  --set secrets.existingSecret=ledger-secrets \
  --set 'extraEnv[0].name=OTEL_EXPORTER_OTLP_ENDPOINT' \
  --set-string "extraEnv[0].value=http://jaeger.$ns.svc:4318" >/dev/null
{ echo "helm install --wait returned at $(date -u +%FT%TZ)"; k get pods -o wide; echo
  echo "API env OTEL_EXPORTER_OTLP_ENDPOINT: $(k get deploy ledger-api -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="OTEL_EXPORTER_OTLP_ENDPOINT")].value}')"
  echo "worker env OTEL_EXPORTER_OTLP_ENDPOINT: $(k get deploy ledger-worker -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="OTEL_EXPORTER_OTLP_ENDPOINT")].value}')"
  echo "API readinessProbe (the /healthz traffic that must not produce spans): $(k get deploy ledger-api -o jsonpath='{.spec.template.spec.containers[0].readinessProbe}')"
  echo; } >>"$out"

k exec deploy/ledger-api -c api -- ledger-entrypoint admin create-project otel-check --reason "O3 OTel check" >>"$out" 2>&1
key=$(k exec deploy/ledger-api -c api -- ledger-entrypoint admin issue-key otel-check o3 --reason "O3 OTel check" 2>/dev/null)
echo "issued key: ldg_*** (masked; length ${#key})" >>"$out"

echo "> ingest: python -m ledger.bench.load --total 5 --concurrency 1 --turns 2 --drain-timeout 180 (inside the API pod)" >>"$out"
printf '%s\n' "$key" | k exec -i deploy/ledger-api -c api -- sh -c \
  'read -r LEDGER_API_KEY; export LEDGER_API_KEY; exec python -m ledger.bench.load --api-url http://127.0.0.1:8080 --api-key-env LEDGER_API_KEY --total 5 --concurrency 1 --turns 2 --drain-timeout 180 --hardware "kind node on the laptop, namespace ledger-otel"' \
  >>"$out" 2>&1
unset key
echo "ingest + drain finished at $(date -u +%FT%TZ); waiting 15 s for the batch span processors" >>"$out"
sleep 15

k port-forward svc/jaeger 19686:16686 >/dev/null 2>&1 & pf=$!
sleep 3
j() { curl -sS --max-time 15 "http://127.0.0.1:19686$1"; }
end=$((SECONDS + 120))
while :; do
  services=$(j /api/services 2>&1 || true)
  if printf '%s' "$services" | grep -q ledger-api && printf '%s' "$services" | grep -q ledger-worker; then break; fi
  [ $SECONDS -ge $end ] && break; sleep 10
done
api_ops=$(j /api/services/ledger-api/operations 2>&1 || true)
worker_ops=$(j /api/services/ledger-worker/operations 2>&1 || true)
api_traces=$(j "/api/traces?service=ledger-api&limit=200&lookback=1h" 2>&1 || true)
post_traces=$(j "/api/traces?service=ledger-api&operation=POST%20%2Fv1%2Ftraces&limit=50&lookback=1h" 2>&1 || true)
worker_traces=$(j "/api/traces?service=ledger-worker&operation=ledger.job&limit=50&lookback=1h" 2>&1 || true)

SERVICES="$services" API_OPS="$api_ops" WORKER_OPS="$worker_ops" API_TRACES="$api_traces" POST_TRACES="$post_traces" \
WORKER_TRACES="$worker_traces" python3 - "$raw" >>"$out" <<'PY'
import json, os, sys

def load(name):
    try:
        return json.loads(os.environ[name])
    except Exception as exc:  # keep the raw text for the record
        return {"unparsed": os.environ[name][:2000], "error": str(exc)}

doc = {n: load(n) for n in ("SERVICES", "API_OPS", "WORKER_OPS", "API_TRACES", "POST_TRACES", "WORKER_TRACES")}
with open(sys.argv[1], "w", encoding="utf-8", newline="\n") as f:
    json.dump(doc, f, indent=1)
    f.write("\n")

def spans(d):
    for t in (d.get("data") or []) if isinstance(d, dict) else []:
        procs = t.get("processes", {})
        for s in t.get("spans", []):
            svc = procs.get(s.get("processID"), {}).get("serviceName")
            tags = {x["key"]: x.get("value") for x in s.get("tags", [])}
            yield svc, s.get("operationName"), tags

services = doc["SERVICES"].get("data") or [] if isinstance(doc["SERVICES"], dict) else []
api_ops = doc["API_OPS"].get("data") or [] if isinstance(doc["API_OPS"], dict) else []
worker_ops = doc["WORKER_OPS"].get("data") or [] if isinstance(doc["WORKER_OPS"], dict) else []
api_spans = list(spans(doc["API_TRACES"]))
job_spans = [s for s in spans(doc["WORKER_TRACES"]) if s[1] == "ledger.job"]
post_spans = [s for s in spans(doc["POST_TRACES"]) if s[0] == "ledger-api" and s[1] == "POST /v1/traces"]
scored = [s for s in job_spans if s[0] == "ledger-worker" and s[2].get("ledger.job.scorer")]
excluded = sorted({op for op in api_ops if "healthz" in op or "metrics" in op}
                  | {s[1] for s in api_spans if "healthz" in (s[1] or "") or "metrics" in (s[1] or "")})

print("\n## Jaeger query API (raw responses in", sys.argv[1] + ")")
print("services:", services)
print("ledger-api operations:", api_ops)
print("ledger-worker operations:", worker_ops)
print("ledger-api spans read:", len(api_spans), "| POST /v1/traces spans:", len(post_spans))
print("ledger.job spans read:", len(job_spans), "| with ledger.job.scorer set:", len(scored))
print("scorers seen on ledger.job spans:", sorted({s[2].get("ledger.job.scorer") for s in scored}))
print("operations or spans naming healthz/metrics:", excluded or "none")
print()
print("services list ledger-api and ledger-worker:", "yes" if {"ledger-api", "ledger-worker"} <= set(services) else "no")
print("at least one POST /v1/traces span:", "yes" if post_spans else "no")
print("at least one ledger.job span with ledger.job.scorer:", "yes" if scored else "no")
print("no spans for /healthz or /metrics:", "yes" if not excluded else "no")
PY
{ echo; free -m; } >>"$out"
echo "done: $out (namespace removed on exit)"
