#!/usr/bin/env bash
# Dispatch the registered 20 CI runs serially to keep model load consistent.
set -euo pipefail
campaign=$(python -c 'import uuid; print(uuid.uuid4().hex)')
out="scratchpad/l5b-$campaign"
mkdir -p "$out"
repo=hashithhh/ledger
for n in {1..20}; do
  gh workflow run l5b.yml -R "$repo" --ref main -f campaign="$campaign" -f trial="$n"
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
  gh run watch -R "$repo" "$id" --exit-status || { echo "INCOMPLETE: $title" >&2; exit 2; }
  gh run download -R "$repo" "$id" -n l5b-trial -D "$out"
done
python -m ledger.bench.l5b report --out-dir "$out"
