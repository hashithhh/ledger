# Runbook: L2, at least 200 turns from a scripted Nexus workload

**Owner-run.** Nothing here has been run against Nexus. Commands are taken from the code
(`src/ledger/adapters/nexus.py`, `src/ledger/workload.py`, `src/ledger/admin.py`); anything not
checked against a live Nexus is marked UNVERIFIED.

L2 (results ledger): turns ingested from a Nexus **scripted workload**. Target ≥ 200; kill < 50
(below 50 the dogfooding claim is dropped). It counts **ingested turns**, not scores.

## What you provide

1. A running Nexus, the deployed instance or a local one, with **real documents** loaded (your choice
   of corpus). Nexus code is not modified.
2. A **scripted question list** of at least 200 questions. It lives outside this repo if it is personal.
3. A **read-only** Postgres DSN for Nexus's database (the adapter opens it read-only and never reads
   `user_id`).
4. A running Ledger (`docker compose up -d --build`) and a project with an API key.

## Steps

### 1. Ledger project and key

```bash
docker compose up -d --build
# LLM scorers need content: opt in for this project only (ADR-013; default is metadata-only)
docker compose run --rm api admin create-project nexus-l2 --store-content --reason "L2 scripted workload"
docker compose run --rm api admin issue-key nexus-l2 l2-adapter --reason "L2 ingest"   # prints the key once
```

Put the key in an env var (for example `LEDGER_API_KEY`). Never paste it into a file in the repo.

### 2. Drive Nexus with the scripted questions

Ask every scripted question through Nexus's normal chat path, so that each answer produces an
`attribution_runs` row. **How you drive it (UI or script) is up to you.** Ledger's workload runner
cannot call Nexus directly: its HTTP agent contract (`POST {question_id, question}` → `{output, ...}`)
is not a Nexus endpoint, and building a shim would mean touching Nexus. UNVERIFIED whether Nexus has a
compatible endpoint.

Record the start time (UTC). You pass it as `--since` so only this run's turns are ingested.

### 3. Ingest from Nexus into Ledger (read-only on Nexus)

```bash
python -m ledger.adapters.nexus \
  --nexus-dsn "postgresql://<readonly-user>@<host>:<port>/<nexus-db>" \
  --ledger-url http://127.0.0.1:8080 --api-key-env LEDGER_API_KEY \
  --dataset nexus-scripted-workload --since <run-start-UTC-timestamp, e.g. 2026-10-05T09:10:00Z> --limit 1000
```

Known gap (from the adapter): Nexus manifests carry **no tool calls**, so tool-call correctness is not
measured on these turns and path efficiency is low-confidence. Options and the honest L2 sentence:
`docs/notes/nexus-tool-call-gap.md`. `--since` is cast to a timestamp: pass the run's start time, not just its date,
or earlier turns from the same day are ingested too. Messages that only have failed runs
are skipped.

### 4. Count

- The adapter prints its own counts. Keep that output.
- Cross-check in Ledger: `GET /v1/stats` with the key returns this project's job states; the turn count
  is the number of distinct turns ingested for project `nexus-l2`. UNVERIFIED: whether one SQL count
  should be the official L2 number. Suggested: `SELECT count(*) FROM turns t JOIN projects p ON
  p.id = t.project_id WHERE p.name = 'nexus-l2'`.

## What to record (a new row in `docs/results-ledger.md` → Measurements)

| Field | Example |
|---|---|
| Date (UTC) and run start/end | 2026-10-05, 09:10–11:40Z |
| Dataset label | `nexus-scripted-workload` (as passed to `--dataset`) |
| Corpus | which real documents, how many (no personal content in the repo) |
| Questions asked / Nexus turns produced / turns ingested / skipped (failed-only) | 220 / 214 / 212 / 2 |
| Nexus instance and commit | deployed vs local, commit hash |
| Nexus agent model | as reported in `run_metadata.model_used` |
| Ledger commit, hardware | `git log -1`, CPU/RAM, Docker resources |
| Verdict vs target | ≥ 200 PASS; < 50 kill |

## Dry run first (no Nexus): the bundled seeded agent

This exercises the same Ledger side (ingest, counting) with the synthetic workload (208 questions).
It does **not** count toward L2.

```bash
docker compose run --rm api admin create-project l2-dry --store-content --reason "L2 dry run"
docker compose run --rm api admin issue-key l2-dry dry --reason "L2 dry run"   # export as LEDGER_API_KEY
python -m ledger.examples.seeded_agent --workload workloads/synthetic-helpdesk.json --port 9000 &
python -m ledger.workload workloads/synthetic-helpdesk.json --run-label l2-dry-1 \
  --agent-url http://127.0.0.1:9000/answer --ledger-url http://127.0.0.1:8080 --api-key-env LEDGER_API_KEY
```

Checked 2026-10-02 without Docker: every flag above matches the CLIs' `--help` (`ledger.adapters.nexus`,
`ledger.workload`, `ledger.examples.seeded_agent`, `admin create-project/issue-key`); the seeded agent answers
POST on any path (so `/answer` works); the adapter converts a synthetic manifest into a trace that validates
against the trace schema (1 turn, retrieved context kept, `tool_calls` empty). The compose-backed dry run below
was NOT executed (Docker not started: memory gate).

Expected: the runner's JSON report shows `questions: 208` and `ingested_new: 208` on the first run;
re-running the same label replays idempotently (`replayed: 208`). If Docker is not running, start it
first.
