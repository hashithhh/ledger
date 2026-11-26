#!/usr/bin/env bash
# O5 (vault 4.7 analogue): load test on Kubernetes, the load generator INSIDE the cluster.
# For each configuration (1 API + 1 worker, then 2 API + 2 workers): a fresh install of the chart into
# namespace ledger-load (image built from this checkout and kind-loaded, chart default resources),
# a project and key from `ledger-entrypoint admin` (the key goes into a Secret over stdin, never on a
# command line or in the output), then a Job running the existing harness unchanged:
#   python -m ledger.bench.load --api-url http://ledger-api:8080 --total 1500 --concurrency 16 --turns 3
# Its JSON report (from the Job's log) is saved; the namespace is removed after each configuration.
# Usage (repo root): bash scripts/k8s/load.sh
set -euo pipefail
root=$(git rev-parse --show-toplevel); cd "$root"
cluster=${CLUSTER:-ledger}; ns=ledger-load; ctx="kind-$cluster"
sha=$(git rev-parse HEAD); tag="smoke-$sha"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
out="docs/results/deploy/k8s-load-$stamp.txt"; json="docs/results/deploy/k8s-load-$stamp.json"
TOTAL=1500; CONC=16; TURNS=3; DRAIN=900
k() { kubectl --context "$ctx" -n "$ns" "$@"; }

if pgrep -af "[s]cripts/perf/|[l]edger.perf_host_linux|[n]vidia-smi pmon" >/dev/null; then
  echo "an L8 perf session is running; nothing done" >&2; exit 3
fi
if kubectl --context "$ctx" get namespace "$ns" >/dev/null 2>&1; then
  echo "namespace $ns already exists; nothing done" >&2; exit 4
fi
teardown() {
  helm --kube-context "$ctx" uninstall ledger -n "$ns" --wait >/dev/null 2>&1 || true
  kubectl --context "$ctx" delete namespace "$ns" --wait=true >/dev/null 2>&1 || true
}
trap teardown EXIT

{
  echo "# O5 load test on Kubernetes (load generator in-cluster), commit $sha, $(date -u +%FT%TZ)"
  lscpu | grep -E '^(Model name|CPU\(s\)):'; echo "kernel $(uname -r)"; free -m; echo
  echo "harness: python -m ledger.bench.load --total $TOTAL --concurrency $CONC --turns $TURNS --drain-timeout $DRAIN (unchanged, run as a Job)"
  echo "chart resources (values.yaml defaults, not overridden):"
  sed -n '/^api:/,/^worker:/p;/^worker:/,/^# Migrations/p;/^postgres:/,/^metrics:/p' deploy/helm/ledger/values.yaml | grep -E '^[a-z]+:|replicas|requests|limits'
  echo "load Job resources: requests cpu 250m memory 256Mi, limits cpu 2 memory 1Gi"
  echo
} >"$out"
docker build -q -t "ledger:$tag" . >/dev/null
kind load docker-image "ledger:$tag" --name "$cluster" >/dev/null

results=()
for cfg in "1 1" "2 2"; do
  read -r apis workers <<<"$cfg"
  label="api${apis}-worker${workers}"
  a=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
  if [ "$a" -lt $((3 * 1024 * 1024)) ]; then
    echo "## $label: NOT RUN (MemAvailable $((a / 1024)) MiB < 3072)" >>"$out"; continue
  fi
  kubectl --context "$ctx" create namespace "$ns" >/dev/null
  k create secret generic ledger-secrets --from-literal=postgres-password="$(openssl rand -hex 24)" >/dev/null
  helm --kube-context "$ctx" install ledger deploy/helm/ledger -n "$ns" --wait --timeout 8m \
    --set image.repository=ledger --set-string image.tag="$tag" --set image.pullPolicy=Never \
    --set secrets.existingSecret=ledger-secrets \
    --set api.replicas="$apis" --set worker.replicas="$workers" >/dev/null
  k exec deploy/ledger-api -c api -- ledger-entrypoint admin create-project load --reason "O5 load test" >/dev/null
  k exec deploy/ledger-api -c api -- ledger-entrypoint admin issue-key load o5 --reason "O5 load test" 2>/dev/null \
    | tr -d '\n' | k create secret generic load-key --from-file=key=/dev/stdin >/dev/null
  { echo "## $label: installed $(date -u +%FT%TZ)"; k get pods -o wide; echo; } >>"$out"
  k apply -f - >/dev/null <<EOF
apiVersion: batch/v1
kind: Job
metadata: {name: load}
spec:
  backoffLimit: 0
  template:
    spec:
      restartPolicy: Never
      securityContext: {runAsNonRoot: true, runAsUser: 10001, runAsGroup: 10001, seccompProfile: {type: RuntimeDefault}}
      containers:
        - name: load
          image: ledger:$tag
          imagePullPolicy: Never
          command: ["python", "-m", "ledger.bench.load"]
          args: ["--api-url", "http://ledger-api:8080", "--api-key-env", "LEDGER_API_KEY",
                 "--total", "$TOTAL", "--concurrency", "$CONC", "--turns", "$TURNS",
                 "--drain-timeout", "$DRAIN",
                 "--hardware", "kind on the laptop; $label; chart default resources; load Job in-cluster"]
          env:
            - name: LEDGER_API_KEY
              valueFrom: {secretKeyRef: {name: load-key, key: key}}
          resources: {requests: {cpu: 250m, memory: 256Mi}, limits: {cpu: "2", memory: 1Gi}}
          securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}}
EOF
  status="NOT complete (timeout 1200 s)"; end=$((SECONDS + 1200))
  while [ $SECONDS -lt $end ]; do
    st=$(k get job load -o jsonpath='{.status.succeeded}/{.status.failed}' 2>/dev/null || true)
    case "$st" in 1/*) status=complete; break;; */1) status=FAILED; break;; esac
    sleep 5
  done
  report=$(k logs job/load 2>&1 || true)
  { echo "Job: $status at $(date -u +%FT%TZ)"; echo "$report"; echo;
    echo "pods after the run:"; k get pods -o wide; echo; free -m; echo; } >>"$out"
  results+=("$(LABEL="$label" STATUS="$status" REPORT="$report" python3 -c 'import json,os
try: r=json.loads(os.environ["REPORT"])
except Exception: r={"unparsed": os.environ["REPORT"][-2000:]}
print(json.dumps({"config": os.environ["LABEL"], "job": os.environ["STATUS"], "report": r}))')")
  teardown
done

printf '%s\n' "${results[@]}" > "$json.lines"
python3 - "$json.lines" "$json" >>"$out" <<'PY2'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
with open(sys.argv[2], "w", encoding="utf-8", newline="\n") as f:
    json.dump({"measurement": "O5 load test on Kubernetes, SYNTHETIC traces", "runs": rows}, f, indent=1)
    f.write("\n")
print("\n## Summary (no pass/fail target)")
for r in rows:
    rep = r["report"]
    i = rep.get("ingest") or {}
    s = rep.get("scoring") or {}
    lat = i.get("latency_ms") or {}
    print(
        f"{r['config']}: job {r['job']}; ingest {i.get('created')}/{i.get('requests')} created, "
        f"{i.get('requests_per_s')} req/s, {i.get('turns_per_s')} turns/s, p50 {lat.get('p50')} ms, "
        f"p95 {lat.get('p95')} ms, p99 {lat.get('p99')} ms, 429s {i.get('rejected_429')}, "
        f"errors {i.get('errors')}; scoring {s.get('status')}, {s.get('jobs_done')} jobs, "
        f"{s.get('jobs_per_s')} jobs/s, dead {s.get('jobs_dead')}"
    )
PY2
rm -f "$json.lines"
echo "done: $out / $json (namespace removed)"
