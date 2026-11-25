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
