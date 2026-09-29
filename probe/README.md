# Ledger P0 — judge probe

Measures whether an LLM judge scores the same turn consistently, before any Ledger
service code exists. Its verdict feeds gate **G1** and ADR-006. Design source of truth:
the vault (`Ledger - Master Progress`, P0 and results-ledger row L1).

**Scope:** the two LLM-judged scorers, task completion and groundedness. Tool-call
correctness and path efficiency are programmatic, so their run-to-run σ is 0 by construction.

## Setup (Windows, as run on 2026-09-29)

```sh
uv venv probe/.venv --python 3.13
uv pip install -r probe/requirements.txt --python probe/.venv/Scripts/python.exe
probe/.venv/Scripts/python.exe -m pytest probe -q
```

`requirements.txt` is pinned by `uv pip compile requirements.in`.

## The four commands

```sh
python probe/ledger_judge_probe.py check    # ping each judge once; prints only what it observed
python probe/ledger_judge_probe.py freeze   # validate everything, write probe/FROZEN.json
python probe/ledger_judge_probe.py run      # score every turn; resumable; --judge NAME for one judge
python probe/ledger_judge_probe.py report   # results/report.md + report.json
```

| Command | Refuses when |
|---|---|
| `check` | a judge's `base_url` or `model` is unset. It needs neither the temperature nor `agent_model`, and sends no temperature. |
| `freeze` | `results/calls.jsonl` exists; `turns.jsonl` or `labels.jsonl` is missing or invalid; any turn is unlabelled, or a label has no turn; `shipping_temperature` or `agent_model` is unset; a paraphrase uses different inputs from its canonical prompt. |
| `run` | `FROZEN.json` is missing, or any frozen file's hash has changed. |
| `report` | the same hash check fails, or any planned call is still missing. |

Exit codes: `0` ok · `2` refused · `3` `run` interrupted (rate limit or HTTP error after retries; rerun to resume).

`run` appends one line per call to `results/calls.jsonl`. Each call is keyed
`(judge, turn_id, scorer, condition, paraphrase, run_idx)`. A rerun skips completed
keys, so an interruption loses nothing. Parse failures are kept as data: status
`parse_failure`, both attempts logged. A call that failed at the HTTP level is logged
as `http_error` and redone on the next run.

## Blind-label workflow (the order is enforced)

1. Export about 20 of Nexus's existing live turns to `probe/data/turns.jsonl`, one JSON object per line:
   `{"id", "question", "retrieved_context": str | [str], "answer", "tool_calls": [...], "source": "synthetic"}`
2. **Before any judge output exists**, write `probe/data/labels.jsonl`, one line per turn:
   `{"id": "...", "task_completion": "pass"|"fail", "groundedness": "pass"|"fail", "note": "optional"}`
3. Review `prompts/*.txt` (drafted by Claude) and `thresholds.yaml` (the pre-registration).
4. Fill `config.yaml`: shipping temperature, agent model, both judges, and prices if you have checked them.
5. `check` → `freeze` → commit `FROZEN.json` → `run` → `report`.

Once frozen, changing any hashed input blocks `run` and `report`. Hashes are taken with
CRLF normalised to LF, so a git checkout on Windows does not break them. If a threshold
turns out to be wrong, do not edit it: add a new entry (L1b) in a new probe version and
keep the old one visible.

## What you do by hand (Claude does not)

- Choose the turns and export them. Label them, blind.
- Choose and provide the judges: install a local server, pull a model, export the API key env var.
  Enter prices and rate limits only after checking them yourself.
- Set `shipping_temperature` and `agent_model`.
- Review the paraphrases and thresholds before `freeze`.
- Read the report, decide G1, write ADR-006.

## Tests

`pytest probe` uses a FAKE judge (an httpx `MockTransport`, plus one test on a real
localhost socket) and FAKE turns from `tests/fixtures/`. Tests run in pytest's `tmp_path`;
nothing is written to `probe/data/`.
