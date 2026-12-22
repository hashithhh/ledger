# Ledger

Sole developer: Hashith Alakunta.

When an AI agent fails, Ledger turns that failure into a regression test. It scores what the agent
did, asks a person to approve the failures worth keeping, and re-runs them on every change so the
same mistake can't be merged twice.

You host it yourself: a FastAPI service, PostgreSQL, background workers, a small React review page,
and a GitHub Action.

## Results

| What was tested | Result | Limit |
|---|---|---|
| Agent questions answered and recorded ([L2](docs/results-ledger.md)) | **209**, target 200 | A scripted run of one app, Nexus. Not production traffic |
| Worker crashes ([L7](docs/results-ledger.md)) | **0 of 2,000** turns lost or scored twice in 100 crash trials | Used a fake judge |
| Planted regressions caught ([L5, L5c](docs/results-ledger.md)) | **5 of 5** with conversations stored | Only **1 of 5** in the default metadata-only mode. Agent and judge were deterministic |
| How much the AI judge varies ([L1 final](docs/results-ledger.md)) | Groundedness passed. Task completion **missed its target**: σ 0.130, target 0.10 | 80 real Nexus turns, one local 4B model |

**Not measured:** whether the AI judge agrees with people (L3). Three labelling passes gave no usable
agreement number, so none is claimed. Grouping similar failures also failed its test, at about 49%
precision against a 70% minimum, and is switched off.

Every target was written down before its run. The [results ledger](docs/results-ledger.md) keeps the
failures as well as the passes.

## How it works

```
agent ──▶ ingest API ──▶ PostgreSQL ──▶ workers ──▶ scores, each with a written reason
                                                       │ low score
                                                       ▼
          CI gate ◀── approved tests ◀── a person approves or discards it
```

- **Ingest** accepts Python traces, OpenTelemetry exports or Nexus records. Sending the same trace
  twice stores it once.
- **Workers** take jobs from a PostgreSQL table. If one dies, its job returns to the queue, and the
  old worker can no longer save a result.
- **Four scorers** cover task completion, groundedness, tool calls and path length. Two use an AI
  judge and two are plain code.
- **Review** needs a written expected behaviour before a failure becomes a test.
- **The gate** exits 0 for a pass, 1 for a regression, and 2 when the judge or infrastructure failed.

The reasons behind these choices are in the [design records](docs/adr/README.md).

## Quick start

You need Docker with Compose.

```bash
docker compose up -d --build
docker compose run --rm api admin create-project demo --store-content
docker compose run --rm api admin issue-key demo ci --reason "CI gate"   # prints the key once
export LEDGER_API_KEY=ldg_...
```

Open `http://127.0.0.1:8080/ui/` for the review page. Then record an agent from Python:

```python
from ledger.client import LedgerClient, Tracer

tracer = Tracer(LedgerClient("http://127.0.0.1:8080", api_key), agent="support-bot", model="my-model")

@tracer.trace
def answer(question: str) -> str:
    ...
```

`--store-content` keeps questions and answers. Leave it out and only metadata is stored: that is more
private, but the AI scorers don't run and the gate sees much less. Ledger has no automatic deletion yet.

Once a test is approved, run the gate:

```bash
ledger run --agent my_agent.entry:answer
```

## More

- [Setup, deployment and the full measurement table](docs/details.md)
- [Architecture](docs/architecture.md) and [technical write-up](docs/writeup.md)
- [What similar tools already do](docs/details.md#prior-art-and-what-is-left-to-claim)
- [What is not shown](docs/details.md#what-is-not-shown)
- [Contributing](CONTRIBUTING.md) and [licence](LICENSE)
