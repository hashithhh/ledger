# ADR-025: Stored content expires, and one conversation can be erased

**Status: accepted, 2026-12-22.** Builds on ADR-013 (content storage is off by default) and closes the gap
that ADR lists: "Ledger has no deletion or retention mechanism".

## Problem

A project had two choices: never store content, and miss most regressions (1 of 5 in L5c), or store it and
keep it for ever. Questions and answers are often personal data. Nobody could set a time limit, and nobody
could act on a request to delete one conversation.

## Decision

**A project has a content policy**, set with `admin create-project --content` or `admin set-content`:

| Policy | Content is kept |
|---|---|
| `never` (default) | Not at all. Scoring sees tool names, timings and errors |
| `scored` | Until it has been scored and any case it raised has been decided |
| `30d`, `12h` | The same, and at least this long |
| `forever` | Until an operator erases it. What `--store-content` always meant |

A new policy also applies to content already stored: changing to `never` erases it once it has been scored
and reviewed.

Workers look for expired content every `LEDGER_RETENTION_SWEEP_S` (10 s) and erase it in batches.
`ledger_worker_retention_last_success_timestamp_seconds` shows the last sweep that worked, so an operator
can alert when erasing stops.

**`admin erase-trace PROJECT TRACE --reason` erases one conversation now**, with every copy.

| | Policy expires | `erase-trace` |
|---|---|---|
| Question, answer, context, tool arguments and results | erased | erased |
| Scorer rationales and details, which can quote them | erased | erased |
| Copies in cases | erased; a promoted case keeps its question | erased; the case leaves the suite |
| Copies in gate runs, and answers from those runs | answers erased when the run ends | both erased |
| Metadata the client sent | kept | erased |
| Score values, tool names, timings, ids, past gate verdicts | kept | kept |

### Why nothing brings it back

- **A worker that is still scoring.** The erase takes the trace's open jobs away. The worker's result then
  fails the lease fence (ADR-011) and is dropped, with no new mechanism.
- **A gate run or a result arriving at the same moment.** Those requests take a share lock on the rows they
  copy from. They either finish first and are erased too, or wait and see the content gone.
- **A client that retries its upload.** The trace row and its fingerprint stay, so the retry is answered
  "already received".
- **A database rule.** A turn marked as erased cannot hold content (`erased_turn_has_no_content`).

`tests/test_retention.py` searches every column of every table for the erased text after each scenario.

## Consequences

- A case waiting for review keeps its content however old it is; `GET /v1/stats` counts these.
- A promoted case keeps one question, because that is the test. Erasing the trace removes it too.
- A dead job whose content expired cannot be scored again.
- If a gate run includes a case that is erased half way, the run ends as an error, not as a pass.

## Limits

- The audit log cannot be changed, by design. It holds what reviewers typed: reasons and expected
  behaviour. Reviewers should not paste personal data there.
- Erased rows leave the disk when PostgreSQL vacuums them. Backups keep them until the backups expire.
  Both belong to whoever runs the database.
- Metadata is not treated as content. Agents should not put personal data in it.

## Alternatives

- **Delete the rows.** Scores and past gate verdicts would go with them, and the retry protection too.
- **Encrypt each trace and throw away its key.** It would cover backups as well. It needs key management
  that a self-hosted tool should not force on people; it can be added later under the same command.
- **Redact on the way in.** Pattern matching misses names and free text, and gives a false sense of safety.
