# Nexus adapter: the tool-call gap — decision note

Status: **for the owner to decide** (2026-10-02). Read-only investigation of Nexus at commit `b5ee7f2`
(its working tree had 5 uncommitted modifications by someone else, not read for this note and not touched).
No Nexus file was changed. Paths below are inside `D:\PROJECTS\Nexus\apps\`.

## The gap

`ledger.adapters.nexus` builds one Ledger trace per Nexus turn from the attribution tables
(`attribution_runs`, `attribution_retrievals`, `attribution_claims`) and sends `tool_calls = []`. As a result
`tool_call_correctness` returns 1.0 with low confidence ("No tool calls were made") and `path_efficiency`
has nothing to count, on every Nexus turn.

## What the evidence shows

1. **The attribution manifest has no tool-call record.** `attribution_runs.run_metadata` is written once in
   `api/app/attribution/capture.py` with exactly `agent_name`, `model_used`, `chunk_count`, `memory_count`.
   Besides that, the run has `route` and the ranked retrievals (`source`, `rank`, scores, `content`).
2. **Nexus's "tool calls" are fixed pipeline steps, not model decisions.** `api/app/agents/base_agent.py` emits
   SSE `tool_call` / `tool_result` events for exactly two steps: `hybrid_retrieval` (input `{query[:200]}`,
   output `{memories, chunks}`, `duration_ms`) and `memory_write` (input `{}`; skipped if blocked). No model
   chooses a tool, and no argument schema exists.
3. **Tool calls ARE persisted elsewhere in Nexus.** `chat_messages.tool_calls` (JSONB, migration
   `0004_chat_sessions`) holds the web client's copy of those SSE events: `web/src/hooks/use-agent-stream.ts`
   saves `{tool, agentName, input, output, isError, durationMs}` per call. Migration
   `0010_chat_message_server_id` adds `chat_messages.server_message_id`, documented as the join to the
   attribution tables (keyed by the server's turn id).
4. The data in (3) is **client-written** (the web client is offline-first and posts the message to
   `/sessions`). It exists only for turns asked through the web UI with session persistence, after
   migration 0010. A scripted workload that does not go through the web client would leave no
   `chat_messages` row. Whether L2 is driven through the UI is the owner's choice (runbook step 2).

## Options

| # | Option | Nexus change? | Cost | What tool_call_correctness / path_efficiency would then measure |
|---|---|---|---|---|
| A | **Leave the gap** (current) | no | none | nothing on Nexus (1.0 low-confidence / no count); disclosed |
| B | **Synthesize one `hybrid_retrieval` call from the manifest** (input = query, output = counts per `source`; `memory_write` cannot be derived) | no | small adapter change + tests in Ledger; adapter version bump | almost nothing: a synthesized call never errors and has no schema, so tool_call_correctness is 1.0 by construction; path_efficiency would count a constant 1 step. **Not recommended**: it adds a number with no information |
| C | **Read-only join `chat_messages.tool_calls` via `server_message_id`** | no (reads one more Nexus table, read-only) | adapter SQL + mapping (`tool`→name, `input`→arguments, `isError`→error, `durationMs`) + tests on a synthetic fixture; the adapter docstring and L2 runbook change; one more table read from a personal-data DB (only `tool_calls` + the join key would be selected; `content`, owner and session never read) | real recorded steps for UI-driven turns: tool_call_correctness = fraction of steps without `isError`; path_efficiency counts 1–2 steps. Limited to UI turns, and the data is client-written (UNVERIFIED how faithfully the client copies `isError` and output) |
| D | **Change Nexus to write the steps into `run_metadata`** at capture | **yes** (out of bounds: "Nexus is closed") | owner reopens Nexus: small change in `attribution/capture.py` + a Nexus test + a migration-free JSON key | server-side, same two fixed steps for every turn, regardless of how the turn was driven |

Not an option without a Nexus change: an L2 driver through the workload runner. Its HTTP contract is not a
Nexus endpoint (L2 runbook, step 2).

## What L2 can honestly say if the gap stays (option A)

> "L2: N Nexus turns (scripted questions over the owner's documents, driven by <UI|script>) ingested
> through the read-only attribution adapter; scored by task_completion and groundedness (LLM judge) only.
> Nexus records no per-turn tool calls in its attribution manifests, so tool-call correctness and path
> efficiency were **not measured** on Nexus. Their values on these turns (1.0, low confidence) are
> placeholders and are excluded from every table."

Even with option C or D, the tool scorers would measure two fixed pipeline steps (retrieval and memory write),
not agent tool choice. Their numbers on Nexus would say "did the retrieval/memory step error", nothing more.
L2's claim is about **ingest volume** (≥ 200 turns), and that claim does not depend on this gap.

## Recommendation (mine; owner decides)

Keep **A** for L2 and state the sentence above. Choose **C** only if the owner wants Nexus step errors visible
in Ledger and drives L2 through the web UI. Treat **B** as a trap. **D** reopens Nexus.

UNVERIFIED in this note: that `server_message_id` is populated for every completed assistant turn (only the
migration docstring and the web hook comment say so; no Nexus DB was opened), the share of Nexus turns that
have a `chat_messages` row, and the client's fidelity in copying `isError`/`output`.
