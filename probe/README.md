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
| `check` | a judge's `base_url` or `model` is unset. It needs neither the temperature nor `agent_model`, and sends no temperature. Exits 2 if a call fails or a declared constraint is not honoured. |
| `freeze` | `results/calls.jsonl` exists; `turns.jsonl` or `labels.jsonl` is missing or invalid; any turn is unlabelled, or a label has no turn; `LABELING.md` is missing or still contains `TO BE WRITTEN BY THE OWNER`; `shipping_temperature` or `agent_model` is unset; a paraphrase uses different inputs from its canonical prompt. |
| `run` | `FROZEN.json` is missing, or any frozen file's hash has changed. |
| `report` | the same hash check fails, or any planned call is still missing. |

Exit codes: `0` ok · `2` refused · `3` `run` interrupted (rate limit or HTTP error after retries; rerun to resume).

`run` appends one line per call to `results/calls.jsonl`. Each call is keyed
`(judge, turn_id, scorer, condition, paraphrase, run_idx)`. A rerun skips completed
keys, so an interruption loses nothing. Parse failures are kept as data: status
`parse_failure`, both attempts logged. A call that failed at the HTTP level is logged
as `http_error` and redone on the next run. Every row records the judge's declared
`constrained_decoding`, and every attempt records `finish_reason`.

### What `check` reports, per judge

- HTTP status, latency, the model name the server reports, `usage`, any rate-limit
  headers, and `finish_reason`. `length` is flagged as **TRUNCATED**: raise
  `max_tokens`, or disable thinking on a reasoning model.
- With `constrained_decoding` other than `none`: a second call that asks for a
  non-JSON reply ("hello"). A JSON reply shows the server enforces the constraint;
  a plain-text reply is **NOT HONORED** and makes `check` exit 2.
- With `vram_probe: true`: whole-GPU memory before and after the first call (which
  loads the model), and a **POSSIBLE SPILL TO SYSTEM RAM** warning if it rose by less
  than 80% of `model_size_mib`. If the model was already loaded, the rise understates
  its footprint, so unload it first.

## Getting candidate turns from Nexus (read-only)

```sh
set NEXUS_EXPORT_DSN=postgresql://user:pass@host:5432/research_platform
python probe/export_nexus_turns.py        # -> probe/candidates/nexus_turns.jsonl (gitignored)
```

It uses `SELECT` only, over a read-only connection, and never writes `probe/data/`.
Each candidate is already in the `turns.jsonl` shape, plus a `_meta` block with
`model_used` (evidence for `agent_model`) and `tool_calls_recorded`. Choosing which
~20 go into `data/turns.jsonl` is yours.

## Local judge model

`ledger-judge-qwen3-4b-8k` is `qwen3:4b-instruct-2507-q4_K_M` with an 8,192-token
context (Ollama's default here was 4,096). Rebuild it with:

```sh
ollama create ledger-judge-qwen3-4b-8k -f probe/ollama/Modelfile.qwen3-4b-8k
```

The report flags any call where `prompt_tokens + max_tokens` exceeds a judge's
`context_window`, because the server may cut a prompt that doesn't fit without saying so.

## Which turns each judge sees

A judge's `sources` in `config.yaml` limits it to turns with those `source` values
(`null` means all turns). The report lists every judge's turns, and adds a **common-subset**
section that re-measures all judges on only the turns they all saw, for a like-for-like
comparison. Each judge's own verdict, on its own turns, remains the pre-registered gate.
Per-scorer verdicts are reported alongside it, and agreement never enters any verdict.

## Blind-label workflow (the order is enforced)

1. Export about 20 of Nexus's existing live turns to `probe/data/turns.jsonl`, one JSON object per line:
   `{"id", "question", "retrieved_context": str | [str], "answer", "tool_calls": [...], "source": "synthetic"}`
2. Write the definitions of `task_completed` and `grounded` in `probe/LABELING.md`
   (owner-written; frozen with the labels).
3. **Before any judge output exists**, write `probe/data/labels.jsonl`, one line per turn, exactly these keys:
   `{"id": "...", "task_completed": true|false, "grounded": true|false}`.
   The task-completion judge is compared with `task_completed`; the groundedness judge with `grounded`.
4. Review `prompts/*.txt` (drafted by Claude) and `thresholds.yaml` (the pre-registration).
5. Fill `config.yaml`: shipping temperature, agent model, both judges (including
   `constrained_decoding` and, for the local judge, `model_size_mib`), and prices if you have checked them.
6. `check` → `freeze` → commit `FROZEN.json` → `run` → `report` → `git add -f probe/results/calls.jsonl`.

Once frozen, changing any hashed input blocks `run` and `report`. Hashes are taken with
CRLF normalised to LF, so a git checkout on Windows does not break them. If a threshold
turns out to be wrong, do not edit it: add a new entry (L1b) in a new probe version and
keep the old one visible.

## What you do by hand (Claude does not)

- Write the label definitions in `LABELING.md`. Choose the turns and export them. Label them, blind.
- Choose and provide the judges: install a local server, pull a model, export the API key env var.
  Enter prices and rate limits only after checking them yourself.
- Set `shipping_temperature` and `agent_model`.
- Review the paraphrases and thresholds before `freeze`.
- Read the report, decide G1, write ADR-006.

## Tests

`pytest probe` uses a FAKE judge (an httpx `MockTransport`, plus one test on a real
localhost socket) and FAKE turns from `tests/fixtures/`. Tests run in pytest's `tmp_path`;
nothing is written to `probe/data/`.
