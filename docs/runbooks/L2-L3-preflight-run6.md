# L2 preflight and L3 readiness (run 6, 2026-10-04) — nothing was run against Nexus, nothing was labelled

> Update 2026-10-09 IST: the existing synchronous Nexus query endpoint now has a Ledger-side
> callable bridge (ledger.adapters.nexus_agent:agent). The earlier assertion that a new Nexus
> application endpoint is necessary is superseded. The tool/context evidence gap and the need
> for live services, real documents, and owner labels remain. See docs/runbooks/nexus-gate.md.


Read-only checks by Claude on the owner's machine, 2026-10-03 ~20:40Z (2026-10-04 IST). No score was viewed or
computed on any turn. Base procedures: [`L2-nexus-run.md`](L2-nexus-run.md) (L2) and ADR-006a's last section (L3).

## 1. L2 preflight: state found

| Check | Result | How checked |
|---|---|---|
| Nexus running? | **No.** Nothing listens on 3000 (web), 8000 (API) or 5432 (Nexus Postgres) | `Get-NetTCPConnection -State Listen`; ports from `D:\PROJECTS\Nexus\docker-compose*.yml` and `.env.example` (read-only) |
| Nexus commit | `b5ee7f2` (2026-08-15), unchanged | `git -C D:\PROJECTS\Nexus log -1` |
| Read-only DSN reachable? | **Not testable: `PGPASSWORD` is unset** (process and user scope), no `pgpass.conf`, and the Nexus database is not running | env inspection (presence only, values never read) |
| `LEDGER_API_KEY` exists? | **No** (process and user scope) | presence only |
| Docker | not running; available RAM 375–1,763 MB this session; the 4,104 MB `vmmem` VM is back | `Get-Counter`, `Get-Process` |
| Which Ledger receives the data? | **None is running** (8080 not listening). Two options: compose (`docker compose up -d --build`: db 127.0.0.1:5433, API 127.0.0.1:8080, no port clash with Nexus; needs ≈ 2.7 GB available measured 2026-10-02, plus whatever Nexus's own compose needs, UNVERIFIED) or the native path used in the run-5 dry run (PostgreSQL 16.2 on 55433 + `python -m ledger.entrypoint api`) | compose file; run-5 dry run |
| Scorers on that Ledger | compose default `LEDGER_SCORERS=tool_call_correctness,path_efficiency` (`docker-compose.yml:12`); LLM scorers only if `LEDGER_JUDGE_*` is set | compose file |

### What the `tool_calls = []` gap means for this run (option A: leave and disclose)
- The L2 number (ingested turns ≥ 200) is **unaffected**.
- Every Nexus turn gets `tool_call_correctness = 1.0` and `path_efficiency = 1.0`, both `low_confidence = true`
  (`programmatic.py:47,124; lines as of run 7`). These are placeholders: exclude them from every table, and write "not measured on
  Nexus" for both scorers. No programmatic case can ever be proposed from a Nexus turn.
- With the compose default (programmatic scorers only), the L2 run produces **no meaningful score at all**; that
  is fine, because L2 counts turns.
- Disclosure sentence (from the gap note): "Nexus records no per-turn tool calls in its attribution manifests, so
  tool-call correctness and path efficiency are not measured on these turns."

### Interaction with L3 (decide before L2)
If L3's turns are later drawn from Nexus, **do not let Ledger score them first**: ADR-006a requires that no scorer
output exists before labelling, and `ledger.labelling` cannot see scores stored in Ledger's Postgres. Keep the sets
disjoint: draw L3 turns from **before** the L2 run's start time (L2 ingests only turns after `--since`), or label
the L3 turns before ingesting them anywhere.

## 2. L2: ordered checklist (Git Bash; owner runs; nothing here was executed)

```bash
# 0. Decisions first: tool-call gap = A (disclose)? content storage for nexus-l2 (runbook opts in)?
# 1. Memory: expect >= 2.7 GB available for Ledger compose alone (plus Nexus's own needs)
powershell -NoProfile -Command "(Get-Counter '\Memory\Available MBytes').CounterSamples.CookedValue"
# 2. Start Nexus your usual way, with your REAL documents loaded; record its commit
git -C /d/PROJECTS/Nexus log -1 --format='%h %cs'
# 3. Start Ledger and confirm it is up
cd /d/PROJECTS/Ledger && docker compose up -d --build
curl -s http://127.0.0.1:8080/healthz          # expect {"status":"ok","db":"ok"}
# 4. Project + key (key printed once; keep it out of the repo)
docker compose run --rm api admin create-project nexus-l2 --store-content --reason "L2 scripted workload"
docker compose run --rm api admin issue-key nexus-l2 l2-adapter --reason "L2 ingest"
export LEDGER_API_KEY='<paste the printed key>'
# 5. Read-only Nexus credentials (never on the command line)
export PGPASSWORD='<read-only role password>'
psql "postgresql://<readonly-user>@<host>:5432/research_platform" -c "select count(*) from attribution_runs"   # reachability; optional
# 6. Record the start time to the second, THEN drive >= 220 scripted questions through Nexus's chat path
RUN_START=$(date -u +%Y-%m-%dT%H:%M:%SZ); echo "$RUN_START"
# 7. Ingest (read-only on Nexus)
python -m ledger.adapters.nexus --nexus-dsn "postgresql://<readonly-user>@<host>:5432/research_platform" \
  --ledger-url http://127.0.0.1:8080 --api-key-env LEDGER_API_KEY \
  --dataset nexus-scripted-workload --since "$RUN_START" --limit 1000      # keep the printed "imported N traces" line
# 8. Count (the suggested official number)
docker compose exec db psql -U ledger -d ledger -c \
  "SELECT count(*) FROM turns t JOIN projects p ON p.id = t.project_id WHERE p.name = 'nexus-l2'"
# 9. Clean up secrets from the shell
unset PGPASSWORD LEDGER_API_KEY
```
The database name `research_platform` is from Nexus's `.env.example`; use your real one. UNVERIFIED: whether your
read-only role exists (a role with `SELECT` on `attribution_runs`, `attribution_retrievals`, `attribution_claims` is
enough).

**Record afterwards** (new row in `docs/results-ledger.md` → Measurements): date and RUN_START/end (UTC); dataset
`nexus-scripted-workload`; corpus (which real documents, how many; no personal content); questions asked / Nexus
turns produced / turns ingested / skipped (failed-only), from the adapter line; Nexus instance (deployed or local) and
commit; agent model (`run_metadata.model_used`); Ledger commit (`git log -1`), hardware, Docker or native; the count
SQL result; verdict (≥ 200 PASS, < 50 kill); and the gap sentence above, with both tool scorers "not measured on
Nexus".

## 3. L3 readiness: the real-turn pool (counts only; no content, no scores viewed)

| Source | Turns | Real? | Unseen by any scorer? | Usable for L3 |
|---|---|---|---|---|
| `probe/data/turns.jsonl` (P0) | 15: `owner-usage` 8, `synthetic` 7 (all ids `nexus-…`) | 8 real | **No**: scored in P0 (`probe/results/calls.jsonl` holds their ids) | 0 |
| `probe/v3/data/turns.jsonl` (L1b) | 30, all `synthetic` (ids `l1b-…`) | no | No (scored in L1b) | 0 |
| `probe/candidates/` | only `labels.template.jsonl`; **no export exists** | — | — | 0 |
| Ledger databases | none running (Docker off); the native scratch cluster holds only synthetic test DBs | — | — | 0 |
| Nexus database | not running, no DSN | real | UNVERIFIED | **UNVERIFIED** |

**So 50 blind labels cannot be drawn from what is on this machine today: 0 unseen real turns exist locally.** They
must come from a fresh Nexus export, with the 15 P0 ids (and any L2 turns) excluded. "Per kind" does not apply to
real turns (no injected fault kinds); report the source and the date range instead. ADR-006a also asks for ≥ 10
minority-label turns: export a margin (e.g. 80) so you can keep labelling past 50 if the minority is short, and
record that rule before you start.

Overlap protection that already exists: if the turns file is under `probe/candidates/`, `ledger.labelling` searches
`probe/` (its grandparent) and **refuses** if any id appears in `probe/results/calls.jsonl`, `report.json`,
`report.md` or any `*score*` file. It does **not** check Ledger's Postgres (see findings below).

## 4. L3: the exact commands (owner runs; Git Bash from the repo root)

```bash
# From the repository root, with the read-only Nexus DSN and Ledger DSN exported.
: "${NEXUS_EXPORT_DSN:?}" "${LEDGER_DATABASE_URL:?}"
python probe/export_nexus_turns.py --out probe/candidates/nexus_turns.jsonl
python probe/sample_l3.py
python -m ledger.labelling --turns probe/candidates/l3_turns.jsonl --labels probe/candidates/l3_labels.jsonl
# The owner answers blind. 'q' stops and rerunning resumes. See section 6.
sha256sum probe/candidates/l3_labels.jsonl     # commit THIS hash (BUILD_STATE / results ledger) before any scorer runs
```
The sampler excludes P0 and L1b ids. L2 start time is not a sampling criterion. Apply the ordering rule in section 1 and the score checks in section 6 before labelling. In particular, Path B uses workload trace ids, so a Nexus id lookup alone cannot establish that a Path B turn is unseen. The seed is 20261004. Both output commands refuse to overwrite.
**Where the labels land:** `probe/candidates/l3_labels.jsonl`, one JSON line per turn
`{id, task_completed, grounded, order, seed, labelled_at_utc}`. `probe/candidates/` is **gitignored**
(`.gitignore:26`), so the file itself is not committed; commit its SHA-256 (ADR-006a item 2 allows either).

## 5. Labelling tool: verified on a SYNTHETIC fixture, and the leaks found

Run 2026-10-03 ~20:35Z in the scratchpad (3 FAKE turns, one with leak markers in every non-shown field, one with
markers nested inside shown fields, one whose id encodes an outcome):

| Check | Result |
|---|---|
| End-to-end session (`--seed 3`, 6 answers on stdin) | exit 0; **3 labels written** with `id, task_completed, grounded, order, seed, labelled_at_utc`; shuffled order 1–3 |
| Top-level `source`, `_meta`, `expected_behaviour`, `kind` | **not shown** (allow-list works) |
| Scorer output in `results/calls.jsonl` naming a turn | **REFUSED**, exit 2, no labels file written |
| Turns file with a top-level `rationale` field | **REFUSED**, exit 2 |
| Scores shown at any point | never; **no tool in the repo computes or shows L3 scores** (the "refuse to show scores before labels" property holds vacuously; the ordering is protected only by the refusal above) |

Findings (input → expected → actual; not fixed):
- **L-1 Nested scorer-like fields are displayed.** A tool call `{"name": "search", …, "score": 0.1, "verdict":
  "…"}` and a context item `{"text": …, "label": "…"}` → expected: refused or hidden → actual: printed verbatim
  (`labelling.py:47` checks top-level keys only; `:93,97` print items whole). Real Nexus exports put tool calls from
  `chat_messages` here, so a recorded tool `output` that contains a score-like field would be shown.
- **L-2 The id is shown verbatim.** An id that encodes an outcome (`FAKE-t3-expected-fail`) → shown. Nexus export ids
  are `nexus-<uuid>`, so no leak for the real pool; a hand-made turns file could leak.
- **L-3 Scorer output under an unrecognised name is missed.** `results/judgements.jsonl` naming a turn → expected:
  refuse → actual: labelling started (exit 0). Only `calls.jsonl`, `report.json`, `report.md`, `*score*` are searched
  (`labelling.py:34,61`); `--check results/` then refused correctly.
- **L-4 Scores in Ledger's Postgres are invisible to the check.** Turns ingested into Ledger and scored by the worker
  (e.g. during L2) are not detected. Mitigation is procedural (section 1, "Interaction with L3").
- **L-5 An empty turns file** → exit 0, "0 label(s) written". Harmless; a refusal would be clearer.
- **L-6 Docstring says "parent directory", code searches the grandparent** (`labelling.py:59`).

## 6. Run 7 update (2026-10-04): the labelling tool was hardened; the L3 command changes

`python -m ledger.labelling` now refuses unless it can check Ledger's database for existing scores. Use:
```bash
export LEDGER_DATABASE_URL='postgresql://<read-only-user>@127.0.0.1:5433/ledger'   # password via PGPASSWORD
python -m ledger.labelling --turns probe/candidates/l3_turns.jsonl --labels probe/candidates/l3_labels.jsonl
# only if these turns were never sent to any Ledger:  ... --skip-ledger-check
```
It now also writes `probe/candidates/l3_labels.jsonl.keys.jsonl` (opaque key → id). **Do not open that file or the
labels file until labelling is done**; the screen shows only `key=k…`, never the id. Leaks L-1..L-6 from section 5 are
closed (tests in `tests/test_labelling_blind.py`; BUILD_STATE run 7 Task 2).

## P6 after the owner freezes the labels

Install the probe dependencies in the Ledger environment. Supply the label digest from the
pre-scoring commit and the bootstrap seed fixed before labelling. This path implements the
one-run, ten-minority-label design in ADR-006a. Confirm those proposed choices before labelling.
Only labelled members of the sampled pool are scored.

```bash
uv sync --frozen --extra server
uv pip install --python .venv/bin/python -r probe/requirements.txt
.venv/bin/python probe/l3.py --turns probe/candidates/l3_turns.jsonl \
  --labels probe/candidates/l3_labels.jsonl --labels-sha256 "${L3_LABELS_SHA256:?}" \
  --seed "${L3_BOOTSTRAP_SEED:?}" --out probe/candidates/l3-agreement.jsonl
```

For each scorer, report the labelled and parsed counts, parse failures, rank correlation and
Fisher and paired bootstrap intervals, and kappa at 0.5 with its paired bootstrap interval.
The agreement row also records the confusion table and base rates. An interrupted report lacks
the final complete record. The owner applies ADR-006a to task completion after reviewing the data.
