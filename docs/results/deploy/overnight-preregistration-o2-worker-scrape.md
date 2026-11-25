# Pre-registration: O2, worker heartbeat scrape on the laptop (vault 4.17)

Committed before the run. The result is reported against these criteria unchanged, from one run.

Setup: kind cluster `ledger` on the owner's laptop, Prometheus 30.0.1 chart from `deploy/terraform`
(`kubernetes-pods` job, `scrape_interval: 30s`). The Ledger chart is installed into namespace
`ledger-scrape` from this commit's checkout, image built locally and `kind load`ed
(`scripts/k8s/worker-scrape.sh`, committed with this file). The release and namespace are removed
afterwards.

Measured: `ledger_worker_heartbeat_timestamp_seconds{namespace="ledger-scrape"}` through the
Prometheus HTTP API (port-forward to `svc/prometheus-server`).

PASS only if all three hold:

1. Present: an instant query returns a series within 180 s after `helm install --wait` returns.
2. Two samples at least 30 s apart: the range query `...[5m]` returns at least two scraped samples
   whose scrape timestamps differ by >= 30 s, within 180 s after (1).
3. Advancing: the later of those two samples has a strictly greater value than the earlier one.

FAIL if any of them does not hold. NOT RUN if MemAvailable < 3 GiB before the install.

## Run 1 result (reported unchanged) and run 2 (pre-registered here, before it runs)

Run 1, `docs/results/deploy/d3-laptop-worker-scrape-20261125T210618Z.txt`: INCOMPLETE because of a
harness bug, not a Ledger result. Criterion 1: met by the raw Prometheus responses saved in that file
(series returned from the first query, 21:06:46Z, 4 s after `helm install --wait` returned). The
script's own line "series present: no" is wrong: its `parse` helper raised a SyntaxError under
Python 3.14.4 (backslash-escaped quotes inside a single-quoted `python3 -c`), and `2>/dev/null` hid
it. Criteria 2 and 3: NOT RUN (phase 2 never started). The instant-query values in the file change
every 30 s; that is context, not the pre-registered check.

Fix in this commit: `parse` rewritten without the escapes (tested on run 1's saved response);
parser errors now go to the evidence file instead of /dev/null. Nothing else changed.

Run 2: the same script, the same three criteria, unchanged from above. One run. Its file is the
verdict for O2.
