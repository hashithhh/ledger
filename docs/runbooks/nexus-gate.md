# Nexus gate and scripted-workload bridge

Added 2026-10-09 IST (2026-10-08 UTC). This supplies the missing request/response translation on
Ledger's side. Nexus's existing authenticated POST /api/v1/agents/query accepts query/model and
returns response/model_used/agent_name. No Nexus application changes are needed.

## Native use

Set NEXUS_QUERY_URL to that full endpoint, NEXUS_API_TOKEN to a valid Nexus bearer token, and
optionally NEXUS_MODEL and NEXUS_QUERY_TIMEOUT (seconds; default 120). Supply credentials through
environment variables, never command-line arguments or committed files.

The callable is ledger.adapters.nexus_agent:agent. For an existing Ledger project and promoted
task-completion cases:

~~~bash
ledger run --agent ledger.adapters.nexus_agent:agent --report nexus-gate.json
~~~

The synchronous response has no tool calls or retrieved context. The adapter returns empty arrays
with explicit availability=false metadata and never fills them from the workload's documents.
Use a task-completion-only project/suite. Groundedness, tool-call correctness and path efficiency
are not supported evidence for this bridge. The original attribution-manifest adapter is still the
path for ingesting Nexus retrieval context. Do not mistake the placeholder programmatic scores for
Nexus measurements. Requests are not retried by the bridge, since that can repeat model calls.

## L2 driver

Freeze your question set over real documents before running. Those documents must already be
loaded in Nexus; the bridge does not upload the workload's documents. Then:

~~~bash
python -m ledger.workload "${FROZEN_WORKLOAD:?}" --run-label "${RUN_LABEL:?}" \
  --agent ledger.adapters.nexus_agent:agent --ledger-url "${LEDGER_URL:?}" --api-key-env LEDGER_API_KEY
~~~

Set the workload JSON dataset field to nexus-scripted-workload; it is not a CLI flag.
On a rate-limited LLM tier add `--min-interval`, `--max-consecutive-errors` and, to resume, `--offset`; the
premise checks (Groq model shutdown, measured limits), the question-set tool and the Path B count are in
`docs/runbooks/L2-nexus-run.md` → "Path B".
Use the existing L2 runbook to count actual imported turns and, when needed, import the asynchronously
captured attribution manifests using a recorded --since timestamp. Choose one counting path and
disclose it; never add direct and manifest imports of the same turns as separate observations.
Keep L3 candidate turns separate and unscored until the owner completes blind labels.

## Nexus workflow

docs/examples/nexus-ledger-gate.yml is the workflow installed in Nexus as
.github/workflows/ledger-gate.yml. It is manual until a real run succeeds; it does not silently skip
missing credentials or claim an empty suite passed.

Set these repository secrets in Nexus:
- LEDGER_SOURCE_TOKEN: read access to the private hashithhh/ledger repository.
- LEDGER_API_KEY: the dedicated task-completion-only Ledger project.
- NEXUS_API_TOKEN: a valid token for the existing Nexus query endpoint.

Optionally set repository variable NEXUS_MODEL. Dispatch the workflow with reachable Ledger/Nexus
URLs and an immutable tested Ledger commit. Both services need to be reachable from the chosen runner.
Localhost services on a developer laptop are not reachable from GitHub-hosted runners.

Record L6 only after this real gate runs: suite size, scorer/judge versions, k/min_passes, runner,
start/end and wall-clock, result, and dataset provenance. The synthetic Action exercise in Ledger's
own CI is separate evidence and has not been renamed L6. Once a real configuration is verified,
the owner can enable pull_request triggering and the required check.

## Verification and limits

18 contract tests cover native request mapping, missing evidence, authentication headers, malformed
responses, failures without retries or response-body leakage, URL validation and configuration.
No live Nexus query, model call, L2 measurement or L6 measurement was made in this implementation.
The existing Nexus worktree contained unrelated application changes; those are untouched.

## L5b after L2

Use a dedicated Ledger project with reviewed, promoted task-completion cases and a worker configured
with a real judge. Keep the Nexus deployment, model, sampling settings, documents, Ledger deployment
and judge fixed for all trials. Set NEXUS_MODEL to the exact model identifier Nexus returns and
NEXUS_REVISION to the deployed commit. Supply LEDGER_URL, LEDGER_API_KEY, NEXUS_QUERY_URL and
NEXUS_API_TOKEN as above. The token must remain valid throughout the run.

From the checkout with the Ledger client installed, the local gate campaign runs immediately against those
endpoints. Use a fresh directory for each campaign. It records only counts, digests, versions and run IDs.

```bash
python -m ledger.bench.l5b local --out-dir "scratchpad/l5b-$(date -u +%Y%m%dT%H%M%SZ)"
```

For the registered **20 CI runs**, configure Ledger repository variables L5B_LEDGER_URL,
L5B_NEXUS_QUERY_URL, L5B_NEXUS_MODEL and L5B_NEXUS_REVISION, and secrets L5B_LEDGER_API_KEY and
L5B_NEXUS_API_TOKEN. Both endpoints must be reachable from GitHub's runners. With gh authenticated,
jq installed and the Ledger Python environment active, run:

```bash
bash scripts/l5b-ci.sh
```

Each dispatch runs the actual gate at k=3 and min_passes=2. A regression contributes one false block.
An infrastructure failure leaves the campaign incomplete. The report checks the suite digest, model,
deployment revision, Ledger commit and distinct run IDs before computing the rate. Record the
agent's sampling configuration and judge setup alongside the report. A local campaign is a local result.
