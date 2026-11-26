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

pflog="$(mktemp)"
# kubectl itself in the background (not the `k` function), so $! is kubectl's pid and cleanup kills it
start_pf() { kubectl --context "$ctx" -n "$ns" port-forward svc/jaeger 19686:16686 >>"$pflog" 2>&1 & pf=$!; }
j() { curl -sS --max-time 15 "http://127.0.0.1:19686$1"; }
# Wait until the port-forward answers; restart it if it has exited (run 2 lost it silently).
start_pf
for i in $(seq 1 15); do
  curl -s -o /dev/null --max-time 3 http://127.0.0.1:19686/ && break
  kill -0 "$pf" 2>/dev/null || { echo "port-forward exited; restarting (attempt $i)" >>"$out"; start_pf; }
  sleep 2
done
{ echo "Jaeger pod at query time:"; k get pods -l app=jaeger -o wide; echo; } >>"$out"
# Jaeger v2.21.0 removed the v1 /api/services etc. ("Feat(query)!: remove v1 http endpoints the ui no
# longer calls", jaeger#9260); v2.23.0 serves /api/v3 (apiv3/http_gateway.go, query_parser.go).
tmin=$(date -u -d '-1 hour' +%Y-%m-%dT%H:%M:%SZ); tmax=$(date -u -d '+5 min' +%Y-%m-%dT%H:%M:%SZ)
jfind() {  # jfind <service> [operation]
  local url="/api/v3/traces?query.serviceName=$1&query.startTimeMin=$tmin&query.startTimeMax=$tmax&query.searchDepth=200"
  [ -n "${2:-}" ] && url="$url&query.operationName=$2"
  j "$url"
}
end=$((SECONDS + 120))
while :; do
  kill -0 "$pf" 2>/dev/null || { echo "port-forward exited during the services poll; restarting" >>"$out"; start_pf; sleep 3; }
  services=$(j /api/v3/services 2>&1 || true)
  if printf '%s' "$services" | grep -q ledger-api && printf '%s' "$services" | grep -q ledger-worker; then break; fi
  [ $SECONDS -ge $end ] && break; sleep 10
done
api_ops=$(j "/api/v3/operations?service=ledger-api" 2>&1 || true)
worker_ops=$(j "/api/v3/operations?service=ledger-worker" 2>&1 || true)
api_traces=$(jfind ledger-api 2>&1 || true)
post_traces=$(jfind ledger-api "POST%20%2Fv1%2Ftraces" 2>&1 || true)
worker_traces=$(jfind ledger-worker ledger.job 2>&1 || true)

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

def val(v):  # OTLP JSON AnyValue -> python value
    for k in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if k in v:
            return v[k]
    return None

def spans(d):  # OTLP JSON from /api/v3/traces: {"result": {"resourceSpans": [...]}}
    rs = ((d.get("result") or {}).get("resourceSpans") or []) if isinstance(d, dict) else []
    for r in rs:
        rattrs = {a["key"]: val(a.get("value", {})) for a in (r.get("resource") or {}).get("attributes", [])}
        for ss in r.get("scopeSpans", []):
            for s in ss.get("spans", []):
                tags = {a["key"]: val(a.get("value", {})) for a in s.get("attributes", [])}
                yield rattrs.get("service.name"), s.get("name"), tags

def names(d, key, field=None):
    items = (d.get(key) or []) if isinstance(d, dict) else []
    return [i.get(field) if field else i for i in items]

services = names(doc["SERVICES"], "services")
api_ops = names(doc["API_OPS"], "operations", "name")
worker_ops = names(doc["WORKER_OPS"], "operations", "name")
api_spans = list(spans(doc["API_TRACES"]))
job_spans = [s for s in spans(doc["WORKER_TRACES"]) if s[1] == "ledger.job"]
post_spans = [s for s in spans(doc["POST_TRACES"]) if s[0] == "ledger-api" and s[1] == "POST /v1/traces"]
scored = [s for s in job_spans if s[0] == "ledger-worker" and s[2].get("ledger.job.scorer")]
excluded = sorted({op for op in api_ops if "healthz" in op or "metrics" in op}
                  | {s[1] for s in api_spans if "healthz" in (s[1] or "") or "metrics" in (s[1] or "")})

print("\n## Jaeger query API /api/v3 (raw responses in", sys.argv[1] + ")")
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
ops_ok = isinstance(doc["API_OPS"], dict) and "operations" in doc["API_OPS"]  # an error page proves nothing
print("ledger-api operations query answered:", "yes" if ops_ok else "no")
print("no spans for /healthz or /metrics:", "yes" if ops_ok and not excluded else "no")
PY
{ echo; echo "port-forward log:"; cat "$pflog"; echo "port-forward alive at the end: $(kill -0 "$pf" 2>/dev/null && echo yes || echo no)"; echo; free -m; } >>"$out"
echo "done: $out (namespace removed on exit)"
