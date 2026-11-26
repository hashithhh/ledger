# Proposed decision: the Nexus `tool_calls = []` gap

> Update 2026-10-09 IST: the existing synchronous Nexus query endpoint now has a Ledger-side
> callable bridge (ledger.adapters.nexus_agent:agent). The earlier assertion that a new Nexus
> application endpoint is necessary is superseded. The tool/context evidence gap and the need
> for live services, real documents, and owner labels remain. See docs/runbooks/nexus-gate.md.


**Status: DECIDED, option A (owner, 2026-11-26): leave Nexus unchanged and disclose.** L2 reports the two programmatic
scorers as "not measured on Nexus". Proposed by Claude 2026-10-03 (run 5 Task 5b). Evidence and the full option
analysis: `docs/notes/nexus-tool-call-gap.md` (read-only investigation of Nexus at b5ee7f2) and
`docs/notes/nexus-gap-decision-brief.md`. Nexus is not changed by anything here.

## The gap, re-checked against the code (2026-10-03)

- `src/ledger/adapters/nexus.py` sends `"tool_calls": []` and marks `"tool_calls_available": False` in metadata.
- With no calls, both programmatic scorers return **1.0, low_confidence = true**
  (`src/ledger/scorers/programmatic.py:47` "No tool calls were made, so no call could be wrong."; `:124` "No tool
  calls were made: the shortest possible path."). A 1.0 is never below the 0.5 case threshold (ADR-016), so a Nexus
  turn can **never** produce a programmatic regression case.
- Nexus has no endpoint that the gate or the workload runner can call (L2 runbook, step 2). That is a separate gap
  from this one, and it blocks a Nexus CI gate whatever is decided here.

## Options and their cost

| Option | Nexus change | Cost to the L2 run | Cost / effect for the CI gate |
|---|---|---|---|
| **A. Leave the gap, disclose it** | none | **None.** L2 measures ingested turns (≥ 200); the count is unaffected. Report tool-call correctness and path efficiency as **not measured on Nexus** and exclude their placeholder 1.0s from every table | No programmatic cases from Nexus; LLM-scored cases are possible (project opts in to content). No re-run path (no Nexus agent endpoint) |
| **B. Synthesize one `hybrid_retrieval` call per turn from the manifest** | none | Small adapter change + tests + adapter version bump. Produces a constant (always 1.0 / one step) that **reads as if tool use were measured** | Nothing useful: still no programmatic case can fire |
| **C. Read-only join of `chat_messages.tool_calls` via `server_message_id`** | none (one more table read, `tool_calls` + join key only) | Adapter SQL + mapping + synthetic-fixture tests; **L2 must be driven through the Nexus web UI**, since only UI turns have that row; the data is client-written (fidelity UNVERIFIED); one more read from a personal-data database | Programmatic cases become possible for "retrieval or memory-write step errored" (two fixed pipeline steps, not agent tool choice). Still no re-run path |
| **D. Nexus writes its steps into `run_metadata` at capture** | **yes** (reopens Nexus) | Small Nexus capture change + a Nexus test; works for UI- and script-driven turns | Same cases as C, from server-side data. A Nexus gate still needs a Nexus agent endpoint, which is a second Nexus change |

## Recommendation (mine): **A for L2**

1. **It costs L2 nothing.** L2's claim is ingest volume, and the honest sentence is already written (gap note,
   "What L2 can honestly say").
2. **No option yields a Nexus CI gate.** The missing Nexus agent endpoint does that. Spending adapter work (C) or a
   Nexus change (D) now buys step-error visibility on two fixed pipeline steps, which is not the agent tool use the
   scorers are about.
3. **B is a trap.** It manufactures a metric with no information.
4. **Revisit trigger:** if the owner later decides to add a Nexus agent endpoint (needed for any Nexus gate), make
   that change and **D** together. Both are Nexus changes, and D's data is complete and server-side. Choose **C**
   instead only if step-error visibility is wanted now *and* L2 is driven through the UI.

## What changes if A is accepted
- L2 runbook: no change (it already points at the gap note).
- Results ledger L2 row: include the sentence from the gap note; mark the two tool scorers "not measured on Nexus".
- README: one line under "What is not shown": "On Nexus traces, tool-call correctness and path efficiency are not
  measured (Nexus records no per-turn tool calls)."

UNVERIFIED (unchanged from the gap note): `server_message_id` coverage, the share of Nexus turns with a
`chat_messages` row, and the client's fidelity in copying `isError`/`output`.
