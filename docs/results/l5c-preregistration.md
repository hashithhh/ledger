# L5c: the gate on a metadata-only project — pre-registered before running

Written 2026-10-01 (overnight run 3), after ADR-013b option B was implemented (commit d8a3aee) and **before** the
L5c harness was run. L5 and L5b are unchanged; this is a new row.

## What is measured

The same procedure as L5/L5b (`src/ledger/bench/l5.py`), on a project with **content storage off** (the default
install), using the new reviewer-supplied replay input:

1. Production phase: the seeded agent runs the SYNTHETIC helpdesk workload once per regression kind (rate 0.25,
   same deterministic subset as L5) into a metadata-only project. Scorers: the programmatic ones only
   (tool_call_correctness, path_efficiency); no judge. (The LLM scorers are never enqueued for metadata-only
   projects anyway.)
2. A SIMULATED reviewer promotes every proposed case with its draft as the expected behaviour and, as ADR-013b
   requires, supplies the replay input: the original question, which the harness looks up from the workload by
   the case's trace id (standing in for a reviewer copying it from their own records). The server cannot check
   that it matches the original.
3. Baseline gate run of the unchanged agent; one gate run per regression kind injected at rate 1.0 (caught = run
   `regressed`, exit 1); 20 gate runs of the unchanged agent (false block = run not `passed`).

Harness: `src/ledger/bench/l5c.py` (committed with this file).

## Targets (the owner's, same as L5 / L5b)

| Row | Target | Kill threshold |
|---|---|---|
| L5c | 5/5 injected regression kinds caught on a metadata-only project | < 5/5 |
| L5c-b | ≤ 5% false blocks over 20 gate runs on the unchanged agent | > 20% |

## Prediction, written before running

With content storage off, only what is in metadata can fail a case: tool names, error flags, durations, declared
schemas and expected_min_steps. Of the five kinds:

- `path_loop` (repeated search) → path_efficiency drops → **expected caught**.
- `tool_schema_break` (renamed, mistyped argument) → the tool name is unchanged and no error is raised, and
  arguments are not stored, so the schema check is skipped (`src/ledger/scorers/programmatic.py`) → **expected not
  caught** (no case is even proposed).
- `prompt_change`, `retrieval_degrade`, `hallucination` → visible only to the content scorers (task completion,
  groundedness), which never run on a metadata-only project → **expected not caught**.

So the expected result is **1/5 → FAIL against the 5/5 target**, and **0/20 false blocks**. If the measurement
differs, it is reported as measured.

## Honest label

The agent is deterministic and no judge is involved, so 0 false blocks is close to guaranteed by construction (the
same limit as L5b), and catching is limited to regressions visible in metadata. The reviewer is simulated and
supplies the original question; real reviewers may supply something else, which the server cannot detect.
