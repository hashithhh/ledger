#!/usr/bin/env bash
# Vault 4.18 RAM gate: apply the local environment one stage at a time and record memory after each.
# Stages: 0 nothing up -> 1 kind cluster -> 2 + Argo CD -> 3 + Prometheus/Grafana. A stage is applied
# only while MemAvailable stays >= 3 GiB; monitoring is the first thing dropped.
# Usage (from the repo root): bash deploy/terraform/ram-gate.sh
# Writes docs/results/deploy/ram-gate-<UTC timestamp>.txt. Never prints secrets.
set -euo pipefail
cd "$(dirname "$0")"
root=$(git rev-parse --show-toplevel)
out="$root/docs/results/deploy/ram-gate-$(date -u +%Y%m%dT%H%M%SZ).txt"
min_kib=$((3 * 1024 * 1024))

if pgrep -af "scripts/perf/|ledger.perf_host_linux|nvidia-smi pmon" >/dev/null; then
  echo "an L8 perf session is running; nothing done" >&2; exit 3
fi
umask 077   # terraform.tfstate holds the generated passwords

avail_kib() { awk '/^MemAvailable:/ {print $2}' /proc/meminfo; }
record() {
  {
    echo "## $1  ($(date -u +%FT%TZ))"
    free -m
    docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}' 2>&1 || true
    echo
  } >>"$out"
}
gate() {
  local a; a=$(avail_kib)
  if [ "$a" -lt "$min_kib" ]; then
    echo "STOP before $1: MemAvailable $((a / 1024)) MiB < 3072 MiB" | tee -a "$out"; return 1
  fi
}
apply() { terraform apply -input=false -auto-approve "$@" >>"$out.apply.log" 2>&1; }

{
  echo "# RAM gate, local environment (deploy/terraform). Hardware:"
  lscpu | grep -E '^(Model name|CPU\(s\)):'
  echo "kernel $(uname -r)"
  echo
} >"$out"

terraform init -input=false >/dev/null
record "stage 0: nothing up"
# stage <label> <enable_argocd> <enable_monitoring>. Returns 1 only at the memory gate. A failed
# apply exits the script with status 1 explicitly: `set -e` does not apply inside a function called
# from an && list, so without the check a failed apply was recorded as a finished stage.
stage() {
  gate "$1" || return 1
  if ! apply -var "enable_argocd=$2" -var "enable_monitoring=$3"; then
    echo "FAILED at $1: terraform apply exited non-zero (log: $out.apply.log)" | tee -a "$out"
    [ -f terraform.tfstate ] && chmod 600 terraform.tfstate
    exit 1
  fi
  chmod 600 terraform.tfstate
  record "$1"
}
stage "stage 1: kind cluster" false false &&
  stage "stage 2: + Argo CD" true false &&
  stage "stage 3: + Prometheus, Grafana" true true ||
  echo "stopped at the memory gate; the stages above it stay applied" | tee -a "$out"
echo "done: $out"
