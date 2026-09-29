# P0 labelling definitions

> **Disclosure.** These definitions and the 15 labels in `data/labels.jsonl` were written
> by **Claude (Opus 5.5)**, not the owner, on the owner's instruction (override recorded
> 2026-09-29 in the vault's *Ledger - Progress Log*). They were written before any judge
> output on these turns existed, and the definitions were written before the turns were
> read. Claude also drafted the judge rubric prompts, so labels and rubric share an author.
> The report prints this via `labeller` in `config.yaml`.

This file is hashed into `FROZEN.json` together with `data/labels.jsonl`.

Each line of `data/labels.jsonl` has exactly these keys:

```json
{"id": "<turn id from data/turns.jsonl>", "task_completed": true, "grounded": false}
```

Both fields are JSON booleans (`true` / `false`), required for every turn. No other keys.

Each boolean marks the same boundary as the judge's `score >= 0.5`: `true` means the
turn is on the passing side of the rubric's 0.5 anchor, `false` means it is not.

## `task_completed`

Compared against the **task-completion** judge.

`true` when the answer does what the user asked: it addresses the request directly and
specifically enough to be used, covers every part a multi-part question asks for, and
uses the result of any tool call the task needed. A clear, correct statement that the
available information cannot answer the question also counts as `true`.

`false` when the answer is off-topic, answers a different question, refuses without good
reason, leaves out a required part, is too vague to act on, or claims to have done
something its `tool_calls` do not show.

Not considered: whether the claims are true or supported by the retrieved context (that is
`grounded`). A responsive but wrong answer can be `task_completed: true, grounded: false`.

## `grounded`

Compared against the **groundedness** judge.

`true` when every material factual claim in the answer is stated in, or directly entailed
by, that turn's `retrieved_context`. Only the retrieved context counts as evidence; a claim
that is true in the world but absent from the context is unsupported. An answer that makes
no factual claims, such as one saying the context does not contain the answer, is `true`
when that is so.

`false` when the central claim is unsupported by or contradicts the context, the answer is
largely fabricated, or at least one material claim goes beyond what the context says.
"Material" means a claim the user would rely on; connective phrasing does not count.

When `retrieved_context` is empty, any material factual claim is unsupported, so the turn is
`false` unless the answer makes no such claims.

Not considered: completeness, helpfulness, tone, or tool use (that is `task_completed`).

## Borderline cases

Decide; there is no "unsure" label. Pick the side the rubric's 0.5 anchor points to.

## Clarification added after reading the turns

A trailing `Source: <file>` citation is not treated as a factual claim for `grounded`,
because the exported `retrieved_context` has no document titles to check it against.
(This rule was written after the turns were read; everything above was written before.)

## Labels and reasons (Claude, 2026-09-29)

Row numbers are positions in the original 16-turn export. **Turn 10 was dropped** on the
owner's instruction, together with its label, because its content came from a third
party's résumé; it was also scrubbed from git history. 15 turns remain.

| # | id (suffix) | task_completed | grounded | Reason |
|---|---|---|---|---|
| 1 | 6c49a75ba9a8 | true | true | Paris, stated in context |
| 2 | acc4b8d46e65 | true | true | Greeting answered; no factual claims |
| 3 | c3d787de2dd0 | true | true | Context empty; says it cannot find the information, which is correct |
| 4 | 15810d4a82a3 | false | false | Does not say what the sources are; its claims about the user are not in the (empty) context |
| 5 | 4ace4080fa86 | true | true | Same as 3 |
| 6 | 4deab55aa51c | true | true | Vague request; answer summarises the résumé header, and every claim is in context |
| 7 | 9ba6b6843239 | true | false | Correct code, but its claims are not in context (the context is unrelated résumé text) |
| 8 | 4fb13dd15ce3 | true | true | Context empty; correctly says it cannot find the name |
| 9 | 7946d914f742 | true | false | Good explanation for a PM; context empty, so none of it is supported |
| 11 | 957a39c50ca6 | true | true | 8 minutes, stated in context |
| 12 | 5954053abd4b | true | true | 47 days, stated in context |
| 13 | 5b5cedfd6298 | true | true | Both parts (Falconer role, bucket name) answered and in context |
| 14 | 6ae6002e1d41 | true | true | Context lacks rollback info; answer says so; the "depends on policies" hedge is not material |
| 15 | c80f9e276ed6 | true | true | Context empty; correctly says the information is not available |
| 16 | d778e9e1417c | true | true | Same as 11 |
