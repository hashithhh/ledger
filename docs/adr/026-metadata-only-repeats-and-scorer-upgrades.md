# ADR-026: Tell repeats apart without storing arguments, and a way to upgrade a pinned scorer

**Status: accepted, 2026-12-22.** Refines ADR-013 (metadata-only by default) and completes ADR-020
(cases are pinned to a scorer version).

## Problem

**A false failure in the default mode.** Without a baseline, `path_efficiency` counts repeated identical
tool calls. A metadata-only project drops the arguments, so four *different* searches looked like one search
repeated four times. They scored 0.25, and a good answer went to the reviewer as a failure.

**No way forward after a scorer changes.** ADR-020 makes the gate refuse a case whose scorer version is not
the running one. That is right, but it gave no way to accept the new version. Changing the judge model
would have stopped the whole suite.

## Decision

1. **Work out repeats when the trace arrives**, while the arguments are in memory, and store only the
   result: `tool_calls_meta[i].repeat_of` is the index of the earlier identical call, or null. It says that
   two calls were equal and nothing about their content. `path_efficiency` now gives the same score with and
   without stored content. For older turns, which lack the field, it says it cannot tell and counts errors only.
2. **Both programmatic scorers become `v2`**, because their results can differ: `path_efficiency` as above,
   and `tool_call_correctness` because it no longer downloads a remote `$ref` in a tool's schema.
3. **`admin upgrade-cases PROJECT FROM TO --reason`** moves the promoted cases of one version to another. It
   is explicit and audited, and it does not touch runs that already exist. Run the gate on the unchanged
   agent afterwards. It should pass; if it does not, the new version judges those cases differently.

After this change an existing suite needs, once per project:

    admin upgrade-cases PROJECT prog-path_efficiency/v1 prog-path_efficiency/v2 --reason "ADR-026"
    admin upgrade-cases PROJECT prog-tool_call_correctness/v1 prog-tool_call_correctness/v2 --reason "ADR-026"

## Considered and rejected: checking arguments against the schema on arrival

It would let a metadata-only project catch a broken tool schema. It also means running schemas written by
whoever holds the agent's key inside the API's request path, where a slow regular expression or a nest of
references could block every other client. A project that needs that check can use the `scored` content
policy (ADR-025). It catches all five planted kinds and keeps nothing afterwards, which is a better trade.

## Limit

A metadata-only project still misses changes that only show in the text or the arguments.
