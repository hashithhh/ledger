# Ledger

Sole developer: Hashith Alakunta.

**When an AI agent fails, Ledger turns that failure into a test, so the same mistake cannot be merged twice.**

It scores what the agent did, a person approves the failures worth keeping, and a gate in CI runs them again on
every change. You host it yourself: a FastAPI service, PostgreSQL, background workers, a React review page and a
GitHub Action.

[**Try the live demo**](https://hashithhh.github.io/ledger/) (recorded, nothing to install) or run the whole loop
on your machine:

```bash
docker compose up -d --build
docker compose run --rm api demo
```

![Gate runs: approved tests against versions of the agent, with regressions in red](docs/images/runs.png)

## Results

| Question | Result | Limit |
|---|---|---|
| Does it lose work when a worker is killed? ([L7](docs/results-ledger.md)) | **0 of 2,000** turns lost or scored twice in 100 kills | A fake judge |
| Does it slow down as history grows? ([H1, H2](docs/results/history-preregistration.md)) | **279 jobs a second** with a million finished jobs behind it, 90% of its empty speed. Before the fix it was 2.7 | One laptop, code scorers only |
| Does the gate catch planted regressions? ([L5, L5d](docs/results-ledger.md)) | **5 of 5**, also when conversations are erased after scoring | Rule-based agent and judge. Only 1 of 5 if nothing is ever stored |
| Does it work on a real app? ([L2](docs/results-ledger.md)) | **209** questions to Nexus recorded and scored | A scripted run, not production traffic |
| How steady is the AI judge? ([L1](docs/results-ledger.md)) | Groundedness passed. Task completion **missed its target**: σ 0.130, target 0.10 | One local 4B model |

**Not measured:** whether the AI judge agrees with people (L3). **Tried and switched off:** grouping similar
failures, which was right only 49% of the time.

Every target was written down before its run, and the [results ledger](docs/results-ledger.md) keeps the failures.

## How it works

```
agent ──▶ ingest API ──▶ PostgreSQL ──▶ workers ──▶ scores, each with a written reason
                                                       │ low score
                                                       ▼
          CI gate ◀── approved tests ◀── a person approves or discards it
```

- **The queue is a PostgreSQL table.** Workers take jobs with `SKIP LOCKED` and hold a lease. If one dies, its
  job goes back, and a fencing token stops the old worker from saving a late result
  ([ADR-011](docs/adr/011-queue-lease-retry-and-dead-letter.md)).
- **The cost of a job does not grow with history.** A partial index covers active jobs only, and tests read the
  query plans ([ADR-023](docs/adr/023-cost-per-job-must-not-grow-with-history.md)).
- **A person approves every test.** The agent's key can only send, the CI key can only run the gate, and neither
  can approve a case ([ADR-024](docs/adr/024-api-key-roles.md)).
- **Conversations expire.** Keep them until scored, for 30 days, or never. One command erases a single
  conversation with every copy ([ADR-025](docs/adr/025-content-retention-and-erasure.md)).
- **Runs stay comparable.** Each test is pinned to the scorer version that found it. A mismatch is an error,
  never a silent pass ([ADR-020](docs/adr/020-pin-replay-scorer-version.md)).
- **The gate has three answers:** exit 0 for a pass, 1 for a regression, 2 when the judge or the infrastructure
  failed.

## Use it with your agent

```bash
docker compose run --rm api admin create-project support --content 30d
docker compose run --rm api admin issue-key support bot  --role agent    --reason "sends traces"
docker compose run --rm api admin issue-key support ci   --role ci       --reason "runs the gate"
docker compose run --rm api admin issue-key support asha --role reviewer --reason "approves cases"
```

```python
from ledger.client import LedgerClient, Tracer

tracer = Tracer(LedgerClient("http://127.0.0.1:8080", api_key), agent="support-bot", model="my-model")

@tracer.trace
def answer(question: str) -> str:
    ...
```

Review failures at `http://127.0.0.1:8080/ui/`, then run the gate locally or with the
[GitHub Action](docs/examples/ledger-gate.yml):

```bash
ledger run --agent my_agent.entry:answer
```

It also reads OpenTelemetry exports. Two scorers are plain code; the other two use any OpenAI-compatible judge.

## More

- [Setup, deployment and every measurement](docs/details.md), and [what is not shown](docs/details.md#what-is-not-shown)
- [Architecture](docs/architecture.md), [design records](docs/adr/README.md) and [technical write-up](docs/writeup.md)
- [What similar tools already do](docs/details.md#prior-art-and-what-is-left-to-claim)
- [Contributing](CONTRIBUTING.md) and [licence](LICENSE)
