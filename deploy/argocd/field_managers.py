"""Print kind/name: manager operation time for every managedFields entry of a `kubectl get -o json` list."""

import json
import sys

rows = set()
items = json.load(sys.stdin)["items"]
if items and not any(i["metadata"].get("managedFields") for i in items):
    # kubectl >= 1.21 omits managedFields unless --show-managed-fields is passed.
    sys.exit("no managedFields in the input: run kubectl get with --show-managed-fields")
for item in items:
    name = f"{item['kind']}/{item['metadata']['name']}"
    for m in item["metadata"].get("managedFields", []):
        rows.add(f"{name}: {m.get('manager')} {m.get('operation')} {m.get('time')}")
print("\n".join(sorted(rows)))
