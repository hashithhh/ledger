# ADR vs code drift check (H5) — 2026-10-02

Read-only, at commit 50d9e2b. For each accepted or provisional ADR, the decision's checkable claims were compared
with the code that implements them. Nothing was changed. "Match" means the cited code does what the ADR says. This
check reads code; it does not run it. Runtime behaviour is pinned by the tests named in each ADR, and the
Docker-backed suite was not run tonight (memory gate).

## Drift found

| # | ADR says | Code does | Where |
|---|---|---|---|
| 1 | **ADR-019**: exit 2 when a case "has no stored input to replay (metadata-only project, ADR-013)" | Since ADR-013b option B (d8a3aee, **tests not yet run**), a metadata-only case promoted with a reviewer-supplied input is runnable: the run copies `COALESCE(snapshot->>'input', replay_input)`. Only metadata-only cases promoted **before** migration 0009 (no `replay_input`) still end `error`. ADR-019's text predates ADR-013b | `src/ledger/api/eval_runs.py:119`; `src/ledger/api/regressions.py:151-164`; `migrations/versions/*0009*:22-28` |
| 2 | **README Quick start** (not an ADR, but states ADR-013's consequence): a metadata-only promoted case "is reported as unrunnable, exit 2" | Same as #1: promotion now **requires** `input` for such cases (409 `replay_input_required` otherwise) | `README.md` Quick start paragraph; `regressions.py:161-162`. The README already says the ADR-013b code is "written but its tests have not been run" |

Suggested owner action: once B1's tests have run, amend ADR-019's exit-2 row to "a metadata-only case promoted
without a replay input (legacy, pre-0009)". Update the README sentence in the same change.

## Observation (not drift)

- `Settings.scorers` defaults to `("task_completion",)` (`src/ledger/config.py:38`). With content storage off by
  default (ADR-013), a **non-compose** install with `LEDGER_SCORERS` unset enqueues no job at all: task_completion
  needs content, and ADR-013 says it is not enqueued for metadata-only projects. `docker-compose.yml:12` defaults to
  `tool_call_correctness,path_efficiency`, so the compose install scores. No ADR promises a non-compose default.
  Worth a sentence in `.env.example` or the README.

## Matches

| ADR | Checked claim | Code |
|---|---|---|
| 006 (Accepted) | no default judge; a project enabling task_completion configures its own judge | `config.py:41-42` (empty `judge_base_url`/`judge_model` = no judge) |
| 009 | 413 over 5,000,000 bytes; 411 without Content-Length; 422 over 200 turns; 201 + `Idempotent-Replay: true` on replay; 409 `trace_conflict` | `config.py:17`; `api/app.py:46-48`; `schema.py:17,56`; `api/ingest.py:93-99,115` |
| 010 | 429 when queued+running ≥ 10,000 for **new** traces only; replay/conflict still answered; `Retry-After: 5`; soft bound | `config.py:19`; `api/ingest.py:27,131-136` (the backlog check runs before the write transaction, the documented soft bound) |
| 011 | visibility 300 s, 5 attempts, backoff base 5 s, DB-outage cap 30 s, poll 1 s; `reap` in the worker loop | `config.py:21-25`; `worker.py:33`; `queue.py:68-75,93` |
| 012 | temperature required (no default); `extra_body` cannot override model/messages/temperature/max_tokens; version `llm-<name>/v1/prompt-<sha12>/judge-<model>`; max_tokens 1024, timeout 120 s; self-preference warning | `scorers/judge.py:15,36-52`; `scorers/llm.py:86`; `config.py:46-47`; `scoring.py:69-72` |
| 013 | content off by default | `projects.store_content` default false (migration; not re-read here: pinned by the existing ingest tests) |
| 013b (Accepted B) | metadata-only promotion requires `input` (409 `replay_input_required`); content-stored case rejects it (409 `replay_input_not_allowed`); audit stores a flag + sha256, never the text; DB CHECK limits `replay_input` to promoted metadata-only cases | `api/regressions.py:151-191`; migration 0009 lines 22-28 |
| 014 | retry 429/500/502/503/504 only; 4 retries; 0.5 s doubling, 10 s cap, `Retry-After` capped; bounded queue 1000 | `client.py:38,60-62,88-91,152,161` |
| 015 | 30 samples; value never changed; already-flagged scores left alone; 0 disables | `config.py:27`; `scoring.py:33-49,90-93` |
| 016 | threshold 0.5, per-scorer overrides, values in (0, 1], strictly-below proposes | `config.py:30-31`; `cases.py:27,32-43,83` |
| 017 | dedup default off | `config.py:34`; `scoring.py:80` |
| 018 | k = 3; min_passes = strict majority (k // 2 + 1); early decision; agent crash = failed attempt; dead scoring job = error | `gate.py:19,22-36`; `api/eval_runs.py:232-240` |
| 019 | 0 passed / 1 regressed / 2 error; regression outranks error | `cli.py:28,102`; `gate.py:39-47` |

Not checked in depth (and therefore not claimed): ADR-011's "other exceptions crash the worker" path, and ADR-012's
byte-identity of the prompts. Parity tests pin the latter, and they were not run tonight.
