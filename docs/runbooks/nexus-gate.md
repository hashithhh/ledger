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

### Local Ollama judge

The registered procedure requires a real judge with a fixed configuration across trials. Run the
API and worker for the dedicated L5b deployment against the same database. Give both services
the [L5b Ollama settings](../examples/l5b-ollama.env) so they agree on the scorer version. For native
services on Ollama's host, load the settings before launching those services:

```bash
set -a
source docs/examples/l5b-ollama.env
set +a
```

For containers, put the settings in the deployment's private environment file and use a
worker-reachable address for the same local Ollama server. The runner needs
access to the Ledger and Nexus APIs. The worker calls Ollama on its local network. Confirm the
deployed model with `ollama list` and record its digest and these settings with the report. Use Groq
quota for Nexus answers only, after L2.

### Quota plan and one-command CI run

Let `C` be the number of reviewed, runnable, task-completion cases promoted in the dedicated L5b
project. The registration leaves `C` open. Each of the 20 trials submits three attempts per case,
with one Nexus request per attempt, even if a majority can already be decided. Assuming one Groq
generation per Nexus answer and the L2 planning estimate of 2,300 tokens per answer, the campaign
needs **60 × C Nexus calls** and **138,000 × C Groq tokens**. The Ollama judge adds zero Groq calls.
At 200,000 tokens/day, the token-only estimate is `ceil(138000 × C / 200000)` days. At most 86
average-sized answers or `floor(86 / (3 × C))` complete trials fit in a quota window. Actual usage
per answer and concurrent Nexus traffic can change the available budget.

For the quota window of the final L2 batch, subtract the actual token usage so far from 200,000.
The full L5b campaign fits in the remainder only if `138000 × C` is within that balance. Any suite
with two or more cases exceeds one full quota window. A one-case suite fits only if at least
138,000 tokens remain, meaning L2 and all other traffic used at most 62,000 tokens in that window.
At the same 2,300-token estimate, that allows up to 26 L2 answers when L2 is the only other traffic.

Use the promoted case count as `L5B_CASES`. The offline plan prints the campaign totals and days,
including the estimate for scheduling whole trials. One case costs 60 calls and 138,000 tokens
in one quota window. Ten cases cost 600 calls and 1,380,000 tokens, or seven token-budget days
and ten windows when scheduling whole trials.

```bash
python -m ledger.bench.l5b plan --cases "$L5B_CASES"
```

For the registered **20 CI runs**, configure repository variables `L5B_LEDGER_URL`,
`L5B_NEXUS_QUERY_URL`, `L5B_NEXUS_MODEL` and `L5B_NEXUS_REVISION`, and secrets
`L5B_LEDGER_API_KEY` and `L5B_NEXUS_API_TOKEN`. The Ledger and Nexus endpoints must be reachable
from GitHub's runners. Use a stable branch or tag containing `l5b.yml` as `L5B_REF` for a multi-day
campaign. The dispatcher checks the resolved Ledger commit on each run. With `gh` authenticated,
`jq` installed, the Ledger Python environment active and the Groq budget available after L2, run:

```bash
L5B_REF="${L5B_REF:?set a stable Ledger branch or tag}" bash scripts/l5b-ci.sh --free-tier "${L5B_CASES:?set the promoted case count}"
```

Keep the dispatcher running through completion. The free-tier path spaces Nexus calls by at least
21 seconds and waits 24 hours between batches sized by the estimated daily token budget. It rejects
plans above 28 cases because a single full trial would exceed that budget. The CI trial checks the
planned case count before calling Nexus. It uses `k=3`, `min_passes=2`. A regression contributes one
false block. An infrastructure failure stops the campaign and leaves downloaded evidence in
`scratchpad/l5b-<campaign>`. The report checks the suite digest, model, deployment revision, Ledger
commit and distinct run IDs. Record the agent's sampling configuration and judge setup alongside it.
The `ledger.bench.l5b local` subcommand runs gates locally and produces a local result.

### Fixture dry run

With `LEDGER_TEST_DATABASE_URL` pointing to disposable Postgres (see `tests/conftest.py`), run:

```bash
uv run --extra server --group dev pytest -q tests/test_l5b_campaign.py tests/test_nexus_gate_rehearsal.py
```

The rehearsal uses a promoted fixture case, loopback Nexus and a loopback fixture judge. It verifies
the CI trial artifact and campaign accounting without calling Groq or Ollama.
