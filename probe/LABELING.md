# P0 labelling definitions

**Owner-written.** Fill in both definitions below **before labelling any turn**.
This file is hashed into `FROZEN.json` together with `data/labels.jsonl`, and
`freeze` refuses while any "TO BE WRITTEN BY THE OWNER" marker remains.

Each line of `data/labels.jsonl` has exactly these keys:

```json
{"id": "<turn id from data/turns.jsonl>", "task_completed": true, "grounded": false}
```

Both fields are JSON booleans (`true` / `false`), required for every turn. No other keys.

## `task_completed`

Compared against the **task-completion** judge.

Definition: TO BE WRITTEN BY THE OWNER

## `grounded`

Compared against the **groundedness** judge.

Definition: TO BE WRITTEN BY THE OWNER
