#!/usr/bin/env bash
# Dispatch the registered 20 CI runs serially to keep model load consistent.
set -euo pipefail
dispatch_args=()
if [[ $# -ne 0 ]]; then
  if [[ $# -ne 2 || $1 != --free-tier ]]; then
    echo 'Usage: bash scripts/l5b-ci.sh [--free-tier CASES]' >&2
    exit 2
  fi
  plan=$(python -m ledger.bench.l5b plan --cases "$2")
  echo "$plan" | jq .
  trials_per_day=$(jq -r .trials_per_day <<< "$plan")
  if (( trials_per_day == 0 )); then
    echo 'One full trial exceeds the estimated daily Groq budget.' >&2
    exit 2
  fi
  dispatch_args=(-f "free_tier_cases=$2")
fi
campaign=$(python -c 'import uuid; print(uuid.uuid4().hex)')
out="scratchpad/l5b-$campaign"
mkdir -p "$out"
repo=hashithhh/ledger
ref=${L5B_REF:-main}
ledger_sha=$(gh api --method GET "repos/$repo/commits" -f sha="$ref" -F per_page=1 --jq '.[0].sha')
[[ $ledger_sha =~ ^[a-f0-9]{40}$ ]] || { echo 'Could not resolve the campaign ref.' >&2; exit 2; }
echo "Campaign $campaign on $ref ($ledger_sha). Reports: $out"
for n in {1..20}; do
  if [[ ${#dispatch_args[@]} -ne 0 ]] && (( n > 1 && (n - 1) % trials_per_day == 0 )); then
    echo "Waiting 24 hours for a fresh Groq budget before trial $n."
    sleep 86400
  fi
  gh workflow run l5b.yml -R "$repo" --ref "$ref" -f campaign="$campaign" -f trial="$n" \
    -f expected_sha="$ledger_sha" "${dispatch_args[@]}"
  title="L5b $campaign trial $n"
  id=""
  for _ in {1..60}; do
    id=$(gh run list -R "$repo" --workflow l5b.yml --limit 100 --json databaseId,displayTitle |
      jq -r --arg title "$title" '.[] | select(.displayTitle == $title) | .databaseId')
    [[ -n $id ]] && break
    sleep 2
  done
  [[ $id =~ ^[0-9]+$ ]] || { echo "No unique run found for $title" >&2; exit 2; }
  echo "Trial $n: https://github.com/$repo/actions/runs/$id"
  if ! gh run watch -R "$repo" "$id" --exit-status; then
    gh run download -R "$repo" "$id" -n l5b-trial -D "$out" || true
    echo "INCOMPLETE: $title" >&2
    exit 2
  fi
  gh run download -R "$repo" "$id" -n l5b-trial -D "$out"
  if [[ ${#dispatch_args[@]} -ne 0 && $n -lt 20 ]]; then
    # The next runner must also respect the interval after the last request of this trial.
    sleep "$(jq -r .min_interval_seconds <<< "$plan")"
  fi
done
python -m ledger.bench.l5b report --out-dir "$out"
