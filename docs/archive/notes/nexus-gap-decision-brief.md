# Nexus `tool_calls = []` gap: cost to L2 and to the CI gate (decision brief, 2026-10-02)

> Update 2026-10-09 IST: the existing synchronous Nexus query endpoint now has a Ledger-side
> callable bridge (ledger.adapters.nexus_agent:agent). The earlier assertion that a new Nexus
> application endpoint is necessary is superseded. The tool/context evidence gap and the need
> for live services, real documents, and owner labels remain. See docs/runbooks/nexus-gate.md.


Short companion to `docs/notes/nexus-tool-call-gap.md` (options A–D, evidence, UNVERIFIED items). Nexus is not
changed by anything here. **Status: for the owner to decide.**

## Two facts that drive the costs

1. With no tool calls, both programmatic scorers return **1.0** on every Nexus turn (`tool_call_correctness`: "No
   tool calls were made…"; `path_efficiency`: "No tool calls were made: the shortest possible path.";
   `src/ledger/scorers/programmatic.py`). A 1.0 is never below the 0.5 case threshold (ADR-016), so **Nexus turns can
   never produce a programmatic regression case**. Every Nexus case would have to come from the LLM scorers
   (task_completion, groundedness), which need content stored (ADR-013: the `nexus-l2` project opts in, per the L2
   runbook).
2. The CI gate re-runs each promoted case **against the agent** and re-scores the new turn (ADR-018/019). Nexus has
   **no entry point** that the gate (or the workload runner) can call. Its chat path is not the
   `POST {question_id, question} → {output}` contract, and a shim would be a Nexus change (L2 runbook, step 2). So
   **no option below gives a working Nexus CI gate by itself**: gating Nexus needs a Nexus-side agent endpoint,
   which is a separate owner decision.

## Options

| Option | Cost to the L2 run | Cost / effect for the CI gate |
|---|---|---|
| **A. Leave the gap** | None. L2's claim is ingest volume (≥ 200 turns), unaffected. Tool-call correctness and path efficiency are reported as **not measured on Nexus**, and their 1.0 values excluded from every table | No change: no programmatic cases from Nexus; LLM-scored cases possible; no gate re-run path (fact 2) |
| **B. Synthesize a `hybrid_retrieval` call from the manifest** | Small adapter change + tests; adds a number with no information (always 1.0 / one step) | None useful. Still no programmatic cases, and it would read as if tool use were measured. **Not recommended** |
| **C. Read-only join of `chat_messages.tool_calls`** | Adapter SQL + mapping + tests; **L2 must be driven through the Nexus web UI** (only UI turns have the row; client-written data, fidelity UNVERIFIED); one more personal-data table read (tool calls + join key only) | Programmatic cases become possible for "retrieval / memory-write step errored" (2 fixed pipeline steps, not agent tool choice). Still no gate re-run path (fact 2) |
| **D. Nexus writes the steps into `run_metadata`** | Reopens Nexus (small capture change + a Nexus test); works for UI- and script-driven turns | Same as C for cases, server-side. Gating still needs a Nexus agent endpoint, a second Nexus change |

## Recommendation (mine; the owner decides)

**A for L2.** It costs nothing and the L2 claim (volume) is unaffected. Report the two tool scorers as not measured
on Nexus. **Treat a Nexus CI gate as out of scope** until the owner decides to add a Nexus agent endpoint. That
endpoint, not the tool-call gap, is what blocks gating. If it is added later, choose D at the same time (both are
Nexus changes, and D's data is server-side and complete). Choose C only if the owner wants step-error visibility now
and will drive L2 through the UI.
