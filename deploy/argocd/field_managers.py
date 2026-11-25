"""Print kind/name: manager operation time for every managedFields entry of a `kubectl get -o json` list."""

import json
import sys

rows = set()
for item in json.load(sys.stdin)["items"]:
    name = f"{item['kind']}/{item['metadata']['name']}"
    for m in item["metadata"].get("managedFields", []):
        rows.add(f"{name}: {m.get('manager')} {m.get('operation')} {m.get('time')}")
print("\n".join(sorted(rows)))
