# Compose smoke + one ingest-to-score path — 2026-10-02 (~05:07–05:09Z)

**Result: PASS.** Docker Desktop 29.8.1, WSL2 VM capped at 2 GB by `%UserProfile%\.wslconfig` (added for this run),
image rebuilt from the working tree at commit 4f0cd1b (`docker compose up -d --build --wait`), 44 s for the script.

## `scripts/compose_smoke.sh` (unchanged), output lines

```
ok: healthz 200 with db up: {"status":"ok","db":"ok"}
ok: review queue served at /ui/ with CSP
ok: healthz 503 with db stopped: {"status":"unavailable","db":"unreachable"}
ok: healthz recovered to 200 after db restart
ok: worker survived the db outage and resumed
SMOKE PASS
```

## Ingest → score → low-score detection → case (live stack, curl)

- Project `smoke-e2e-20261002` created with `admin create-project` (content storage OFF, the default); two keys issued
  (`e2e`, and `e2e-read` after the first key was lost between shell calls; neither printed). Both remain in the
  compose database volume (not deleted).
- `POST /v1/traces` with one turn: 6 identical `search` calls, a declared `search` tool, `expected_min_steps` 1 →
  **201** (`turn_count` 1).
- About 1 s later, `GET /v1/turns/{id}`: both jobs `done` in 1 attempt; scores:
  - `path_efficiency` **0.1667** (`prog-path_efficiency/v1`, low_confidence true): "6 tool calls against an expected
    minimum of 1." + the cold-start sentence;
  - `tool_call_correctness` **1.0** (`prog-tool_call_correctness/v1`, low_confidence true): "6/6 tool calls were
    correct. Arguments are not stored (metadata-only project), so schemas were not checked."
- `GET /v1/regressions/pending`: **1 case** (id 1), scorer `path_efficiency`, score 0.1667, threshold 0.5.

## Teardown

`docker compose stop` (containers and the database volume kept; `down -v` would delete the volume). Not run: CI's
`docker compose down -v`.
