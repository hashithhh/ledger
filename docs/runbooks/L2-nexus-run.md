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
`docs/archive/notes/nexus-tool-call-gap.md`. `--since` is cast to a timestamp: pass the run's start time, not just its date,
or earlier turns from the same day are ingested too. Messages that only have failed runs
are skipped.

### 4. Count

- The adapter prints its own counts. Keep that output.
- Cross-check in Ledger: `GET /v1/stats` with the key returns this project's job states; the turn count
  is the number of distinct turns ingested for project `nexus-l2`. UNVERIFIED: whether one SQL count
  should be the official L2 number. Suggested: `SELECT count(*) FROM turns t JOIN projects p ON
  p.id = t.project_id WHERE p.name = 'nexus-l2'`.

## Path B: the workload runner through the Nexus bridge (added 2026-11-26)

Step 2 above says Ledger cannot call Nexus directly. That changed on 2026-10-08: `ledger.adapters.nexus_agent`
(`docs/runbooks/nexus-gate.md`) calls Nexus's existing `POST /api/v1/agents/query`, so the workload runner can
drive Nexus with no Nexus code change. Pick **one** path for the L2 number and disclose it; never add bridge
turns and manifest-imported turns of the same questions together. Path B turns carry no retrieved context
(the synchronous response has none), so groundedness on them is not evidence; the manifest import (steps 3–4)
is still the path that brings retrieval context.

### Premise checks made on the owner's laptop, 2026-11-26

| Check | Result |
|---|---|
| Nexus `.env` model | `llama-3.3-70b-versatile` — **shut down by Groq on 2026-08-16** (console.groq.com/docs/deprecations). Nexus as configured could not answer. The owner's `.env` (gitignored, not in any repo) was changed to `DEFAULT_LLM_MODEL=qwen/qwen3.8-27b` + `LLM_PROVIDER=groq`; the old value is kept as a comment. Config only, no Nexus code change. |
| Groq key | valid: `GET /openai/v1/models` HTTP 200; the list holds `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`, no Llama text models |
| Groq limits for this org (response headers of one 16-token call per model) | `x-ratelimit-limit-requests: 1000` (per day) and `x-ratelimit-limit-tokens: 8000` (per minute), both models. Tokens per day: **UNVERIFIED** (docs table: 200K) |
| Why qwen, not gpt-oss-120b | gpt-oss-120b is a reasoning model: with a small `max_tokens` its whole budget went to `reasoning` and `content` was empty; qwen3.8-27b returned plain content |
| Embeddings | `OPENAI_API_KEY` is empty, so Nexus uses its offline **hash** embeddings (keyword-only retrieval, `embedding_provider_degraded` in the log). L2 counts turns, so this does not block L2, but it must be disclosed in the row; a key added later needs `scripts/reindex_embeddings.py` |
| Nexus on a Groq 429 | returns HTTP 502 (`AgentLLMCallError`); the bridge does not retry. Unpaced, the free tier turns most of a 220-question run into null-output turns |
| Docker | Nexus runs on Docker Compose; the L8 protocol needs Docker **off** during an L8 session. Never run L2 inside an L8 session window |
| Nexus token lifetime (found 2026-11-28 from the Nexus source, not yet seen in a run) | Nexus access tokens expire after `access_token_expire_minutes`, default **30** (`apps/api/app/core/config.py:47` in `hashithhh/nexus-ai`). Path B is paced (S ≥ 30 s per question), so 220 questions take far longer than 30 min: a token minted at the start turns the rest of a batch into HTTP 401 errors. Choose before the run, and disclose the choice in the row: either set `ACCESS_TOKEN_EXPIRE_MINUTES` in the Nexus `.env` for the L2 run only (config, no code change; remove it afterwards), or log in again before each batch and keep batches under 30 min. A 401 turn is an agent error, never an answer |

### Pacing and resuming (runner flags added 2026-11-26)

`python -m ledger.workload ... --min-interval S --max-consecutive-errors N [--offset K]`: calls start at least S
seconds apart; the run stops (exit 3) after N agent errors in a row; its JSON report gives `resume_offset`.
Resume with `--offset <resume_offset>` and a **new** run label (the errored turns are already ingested under
the old label as data). Choose S from measured tokens per question: run a 3-question smoke first under a
separate label (`p02-smoke`, never counted), read the token usage, then S ≥ 60 × tokens_per_question / 8000.

### The question set (P0.2)

The owner writes the questions; nothing here writes, edits or suggests them. `scripts/l2_question_set.py build
QUESTIONS.txt --name p02 --out workloads/p02.json` validates (≥ 200, warns < 220, refuses exact duplicates,
flags near-duplicates) and writes the workload; the owner commits it, and that commit is the freeze.
`scripts/l2_question_set.py verify workloads/p02.json --commit <freeze>` proves the file used in the run is the
frozen one.

### Count for Path B

An agent-error turn is ingested (that is the runner's contract) but it is not a Nexus answer. Report questions
asked, agent errors and turns ingested separately, and count L2 as turns **with** an answer:

```sql
SELECT count(DISTINCT u.metadata->>'question_id') FROM turns u JOIN traces t USING (project_id, trace_id)
JOIN projects p ON p.id = u.project_id
WHERE p.name = 'nexus-l2' AND t.metadata->>'dataset' = 'nexus-scripted-workload'
  AND t.metadata->>'run_label' <> 'p02-smoke' AND NOT (u.metadata ? 'agent_error');
```

It counts distinct question ids, so a question answered under two labels (a wrong `--offset`) still counts once.
`tests/test_workload.py::test_runbook_path_b_count_sql_counts_answered_questions_once` runs this exact query
(read from this file) on a live Ledger: smoke label excluded, errored turns excluded, resume counted, a re-asked
question counted once. Not yet run against a real Nexus run.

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

## Dry run EXECUTED 2026-10-02 ~20:41Z (run 5, Task 6) — SYNTHETIC, does not count toward L2

Run natively, not with compose (Docker was blocked by memory): Ledger API = `ledger.entrypoint api` (uvicorn)
on a native PostgreSQL 16.2 at 127.0.0.1:55433, scorers `tool_call_correctness,path_efficiency`; projects and keys
made with the runbook's `admin create-project … --store-content` / `admin issue-key` commands. Script and full
output: scratchpad `t6_l2_dry.py` / `t6_result.json` (not committed).

| Check | Result |
|---|---|
| Generator `scripts/make_synthetic_workload.py` | exit 0; output **byte-identical** to the committed `workloads/synthetic-helpdesk.json`; 208 questions, 8 documents, dataset `synthetic` |
| Workload runner → seeded agent → Ledger, first run | `questions 208, ingested_new 208, replayed 0, conflicts 0, failed 0, agent_errors 0` (5.3 s) |
| Same `--run-label` again | `ingested_new 0, replayed 208, conflicts 0` (idempotent) |
| Nexus adapter on a **synthetic** Nexus-shaped DB (table shapes from `tests/test_nexus_adapter.py`): 220 runs after `--since` (216 completed, 4 failed-only) + 1 completed run 2 days older | `imported 216 traces (216 new, 0 replayed, 0 failed)`: the older run was excluded by `--since`, the failed-only runs skipped; re-run `0 new, 216 replayed` |
| Runbook count SQL (turns per project) | `l2-dry` 208, `nexus-l2-dry` 216 |
| Nexus turns with any tool call | **0** (the known gap; `docs/archive/review/proposed/nexus-tool-calls-gap-decision.md`) |
| `GET /v1/stats` with the key | 200; 416 jobs queued for `l2-dry` (208 turns × 2 scorers; no worker was running) |

Not exercised: a real Nexus, real documents, compose, a worker draining the jobs, the LLM scorers.

## Checklist: what the real L2 run needs from the owner

1. **Nexus running** (deployed or local) with your **real documents** loaded. Note which instance and its commit
   hash for the result row.
2. **≥ 200 scripted questions**, kept outside this repo if personal. Ask a margin (e.g. 220): L2 counts ingested
   turns, and messages whose runs all failed are skipped (verified in the dry run).
3. **A way to drive Nexus's chat path** (UI or your own script). Record the **UTC start time to the second** before
   the first question; it becomes `--since`.
4. **A read-only Nexus DSN.** The adapter opens it with `read_only = True` and reads only `attribution_runs`,
   `attribution_retrievals` and `attribution_claims` (never `user_id`). A role with `SELECT` on those three tables is
   enough. Keep the password out of the command line and shell history: put it in `PGPASSWORD` or a `.pgpass` entry
   and give `--nexus-dsn` without it.
5. **A running Ledger.** Either `docker compose up -d --build` (needs about 2.7 GB available RAM with the WSL VM capped
   at 2 GB, measured 2026-10-02) or the native path above. Then `admin create-project nexus-l2 --store-content` and
   `admin issue-key nexus-l2 l2-adapter --reason …`.
6. **Env var:** the key in `LEDGER_API_KEY` (or any name passed to `--api-key-env`). No other env var is needed by
   the adapter. Never write the key to a file in the repo.
7. **Decide the tool-call gap first** (recommended: option A, disclose). It changes the wording of the result row,
   not the count.
8. **Run** step 3's adapter command with `--dataset nexus-scripted-workload --since <start> --limit 1000`. Keep its
   printed line (`imported N traces (…)`) and run the count SQL.
9. **Record** the row described in "What to record". Agent model = `run_metadata.model_used`. Verdict: ≥ 200
   PASS, < 50 kill.
