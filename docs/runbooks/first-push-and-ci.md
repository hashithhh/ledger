# Runbook: first push, first CI run, and recording L6

**Owner-run.** The repo has never had a remote; `.github/workflows/ci.yml` and `action.yml` have never
run on GitHub. Nothing below has been executed.

## 0. Before the first push (local checks)

1. `git status` is clean, and `git remote -v` prints nothing.
2. Nothing sensitive is tracked:
   ```bash
   git ls-files | grep -Ei '(^|/)\.env$|secret|\.pem$|\.key$'          # expect no output
   git ls-files probe/results probe/v3/results probe/archive_v1         # expect only report.md/json, FROZEN files, README
   ```
   `probe/results/calls.jsonl`, `probe/results/check.jsonl`, `probe/v3/results/calls.jsonl`,
   `probe/v3/results/check.jsonl` and `probe/archive_v1/results/` are gitignored and must stay untracked.
3. **History scan for the identifiers scrubbed from P0 data.** History was rewritten on 2026-09-30;
   re-check every object before it leaves the machine (the pattern list lives with you, not in the
   repo):
   ```bash
   PAT='<your identifier regex>'
   for o in $(git cat-file --batch-all-objects --batch-check='%(objectname) %(objecttype)' \
              | awk '$2=="blob"||$2=="commit"||$2=="tag"{print $1}'); do
     git cat-file -p "$o" | grep -qE "$PAT" && echo "HIT $o"; done          # expect no output
   ```
4. Make the repository **private** first. Go public only after reading the history scan output.

## 1. Push

```bash
git remote add origin git@github.com:<owner>/ledger.git
git push -u origin main
git tag v0 && git push origin v0     # the example workflow references <owner>/ledger@v0
```

## 2. What to verify in the first CI run (`.github/workflows/ci.yml`)

| Job | Must show | Local reference |
|---|---|---|
| `lint-and-test` | Postgres service healthy; `ruff check` + `ruff format --check` clean; `check-jsonschema` and `actionlint` clean; `pytest -m "not slow"` passes | **no valid local reference yet**: chunk E's 413 passed was the FULL suite including the 3 `slow` tests (CI excludes them), and tests added after E (B1 `tests/test_replay_input.py`, the five `tests/test_review_*.py`) have not been run. Take the reference from the next local `pytest -m "not slow"` run |
| `web` | `npm ci`, lint (= `tsc --noEmit`), Vitest, `vite build` all pass | chunk E: 18/18 Vitest in 5 files, before B1 added `DecisionFormReplay.test.tsx` (not run yet) |
| `image-and-compose-smoke` | `scripts/compose_smoke.sh` passes: healthz 200 → 503 (db stopped) → 200, worker survives the db restart | passed locally on Docker Desktop 29.8.1 |

If a count differs from the local one, write both down; do not edit the tests to match. CI's Postgres is a
plain `postgres:16-alpine` service on 5432; the local test DB (`ledger-test-pg`, 127.0.0.1:55432) runs with
fsync off on tmpfs, so CI timings are not comparable with local ones.

**Local dry run (2026-10-02, no Docker, nothing pushed):** all three YAML files parse;
`check-jsonschema` (vendor.github-actions on `action.yml`, vendor.github-workflows on `ci.yml` and
`docs/examples/ledger-gate.yml`) and `actionlint` are clean; `uv lock --check --offline` is consistent;
`ruff check` and `ruff format --check src tests migrations` are clean; every referenced path exists
(`uv.lock`, `web/package-lock.json`, `scripts/compose_smoke.sh`, `action.yml`); `--extra server`,
`--group dev` and the `slow` marker exist in `pyproject.toml`; web scripts `lint`/`test`/`build` exist;
Python 3.13 and Node 22 match the local versions (3.13.5, 22.16.0). NOT run locally in this dry run: the
pytest, web and compose-smoke jobs. The jobs have no matrix.

**Action versions — checked 2026-10-02 against primary sources** (`git ls-remote --tags` on each action's repo,
the GitHub releases API, each tag's `action.yml`, and GitHub's changelog). The references were **not changed**:

| Reference (where) | Tag exists? | Runtime (`runs.using`) | Latest major (release, date) |
|---|---|---|---|
| `actions/checkout@v4` (ci.yml ×3, ledger-gate.yml) | yes (11d5960a) | node20 | **v7** (v7.0.1, 2026-07-20; tag 3d3c42e5) |
| `actions/setup-python@v5` (ci.yml, action.yml, ledger-gate.yml) | yes (a26af69b) | node20 | **v7** (v7.0.0, 2026-07-20; tag 5fda3b95) |
| `actions/setup-node@v4` (ci.yml) | yes (49933ea5) | node20 | **v7** (v7.0.0, 2026-07-14; tag 82076278) |
| `OWNER/ledger@v0` (ledger-gate.yml) | placeholder: replace with `<owner>/ledger@v0` after the first push and tag | — | — |

GitHub retired Node 20 on Actions runners on 2026-09-23
(https://github.blog/changelog/2026-09-23-node-20-is-no-longer-available-in-github-actions): runners now run
JavaScript actions on Node 24 and users should "update to the latest versions of those actions that support Node 24".
The node20 tags above therefore still exist but run on a runtime they were not released for (whether they still
work: UNVERIFIED, no CI run). **Recommendation: bump all three to `@v7`** (all node24). Breaking changes in v5–v7 that
could touch this repo, from the release notes: runner ≥ 2.327.1 (GitHub-hosted: fine); setup-python v7 removed the
`pip-install` input and EOL Pythons (we pass only `python-version: "3.13"`); setup-node v5 auto-caches when
`package.json` has `packageManager` (web/package.json has none). Pinning to the commit SHAs above is optional
hardening (supply-chain safety, at the cost of manual updates); not done.

Also UNVERIFIED: the service image `postgres:16-alpine` tag and runner image `ubuntu-latest` contents.

## 3. Recording L6: CI wall-clock on the suite

L6 (results ledger): target < 5 min, kill > 15 min. It measures the **gate** (`ledger run` over a
promoted suite) inside a real CI job, not this repo's own CI.

1. In the agent's repository, copy `docs/examples/ledger-gate.yml` to `.github/workflows/`, set
   `vars.LEDGER_URL` and `secrets.LEDGER_API_KEY`, and point `agent:` at the agent entry point.
2. The Ledger server must be reachable from GitHub's runners. Where it is hosted and how it is protected
   is your decision (UNVERIFIED: no hosting has been set up).
3. Open a pull request, let the `ledger-gate` job run, then read its duration:
   ```bash
   gh run list --workflow ledger-gate.yml --limit 1
   gh run view <run-id> --json jobs --jq '.jobs[] | {name, startedAt, completedAt, conclusion}'
   ```
4. Append a row to `docs/results-ledger.md` → Measurements with: date, suite size (promoted cases), k and
   min_passes, the judge used for LLM scorers (model, provider, tier), runner type, job wall-clock, gate
   outcome and exit code, Ledger commit.

**Expect judge throughput to dominate.** A suite of N cases × k attempts needs N×k scorer calls when
the cases use LLM scorers. At the Groq free tier's 8,000 tokens/minute (about 10 calls/minute at the
P0 prompt sizes; an estimate, not a measurement), 50 cases × k = 3 is about 15 minutes, which is the
kill threshold. Programmatic-scorer cases do not call a judge.
