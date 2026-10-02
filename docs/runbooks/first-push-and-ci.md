# Runbook: first push, first CI run, and recording L6

**Owner-run.** **Update 2026-10-03 (run 5):** the first push happened on 2026-10-02 (private repo
`hashithhh/ledger`, `main` at 9a76afa, history and author email unchanged) and the first CI run is recorded in
section 4 below. Sections 0–3 are kept as written; section 5 adds the prepared (not applied) authorship rewrite and
the tested scan commands. `action.yml` itself has still never run on GitHub.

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
| `lint-and-test` | Postgres service healthy; `ruff check` + `ruff format --check` clean; `check-jsonschema` and `actionlint` clean; `pytest -m "not slow"` passes | **local reference now exists (run 5 Task 1, 2026-10-02, main 9a76afa): 12 failed / 524 passed / 6 deselected** (native PG 16.2; the 12 = owner review findings). Earlier text, kept: no valid local reference yet: chunk E's 413 passed was the FULL suite including the 3 `slow` tests (CI excludes them), and tests added after E (B1 `tests/test_replay_input.py`, the five `tests/test_review_*.py`) have not been run. Take the reference from the next local `pytest -m "not slow"` run |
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

## 4. First CI run, observed (run 5, read with `gh run view`, 2026-10-03)

Run **37000555947** (push of 9a76afa to `main`, 2026-10-02 11:21:29Z, 1 m 24 s): **failure**, as expected.

| Job | Result | Detail |
|---|---|---|
| `lint-and-test` | **failure** at `uv run pytest -q -m "not slow"` only (every earlier step passed: setup, ruff, check-jsonschema, actionlint) | **12 failed, 524 passed, 6 deselected in 52.92 s**, identical counts to the local reference; the 12 are the owner review findings (schema 9, ingest-auth 3) |
| `web` | success | `npm ci`, lint, Vitest, build |
| `image-and-compose-smoke` | skipped | `needs: [lint-and-test]` |

**Action versions, observed.** Both jobs logged: `Node.js 20 is deprecated. The following actions target Node.js 20
but are being forced to run on Node.js 24: actions/checkout@v4, actions/setup-python@v5` (lint-and-test) and
`… actions/checkout@v4, actions/setup-node@v4` (web). Their steps **succeeded on Node 24**. So the node20 tags
still work today, with a deprecation warning, which is evidence for one run, not a guarantee. The recommendation
above (bump all three to `@v7`) stands. Not applied: a workflow change is the owner's call, and it would need a
push to test.

The draft branch `draft/owner-fixes` (never pushed) fixes the 12: its local `pytest -m "not slow"` is 605 passed /
0 failed before the Task 4 adversarial tests (which add 7 deliberate finding failures; see BUILD_STATE run 5).

## 5. Authorship rewrite: prepared on a throwaway clone, NOT applied (run 5, 2026-10-03)

All 130 commits (every ref) carry the personal Gmail address as author **and** committer; **the private remote already
has 120 of them**. Prepared and verified on a clone outside the repo (`git clone --no-local`), with
`git-filter-repo` 2.47.0 (installed in a scratch venv, not the repo) and a one-line mailmap. Placeholder address
`ID+hashithhh@users.noreply.github.com`: **the owner supplies the real `<ID>+<user>`** (GitHub → Settings → Emails).

Verified on the clone: per-commit tree hashes identical for `main` (126 commits) and `draft/owner-fixes` (125);
tip trees equal the real repo's (`main^{tree}` f78bf7e5…, `draft/owner-fixes^{tree}` 9bc6f254…); all 130 commits show
the placeholder for author and committer; **0 objects** in the clone contain the old address; commit messages never
contained it (0 before). The real repo was not touched.

Consequences to decide before applying: **every commit hash changes** (BUILD_STATE, the results ledger and commit
messages cite hashes that will no longer resolve; trees and content do not change); the remote needs a **force push**
of every branch, and GitHub may keep old commits reachable by hash for a while. For a private repo with no forks or
pull requests, deleting and recreating the GitHub repo before pushing the rewritten history is the cleaner option
(UNVERIFIED how long GitHub retains unreferenced objects). The co-author trailers (`noreply@anthropic.com`) are
unaffected.

Commands (Git Bash), on a FRESH clone, never on the working repo:
```bash
NEW='<ID>+hashithhh@users.noreply.github.com'          # owner supplies
OLD="$(git -C /d/PROJECTS/Ledger log -1 --format=%ae main)"
git clone --no-local /d/PROJECTS/Ledger /c/tmp/ledger-rewrite && cd /c/tmp/ledger-rewrite
git branch draft/owner-fixes origin/draft/owner-fixes   # every branch you want kept
printf 'hashithhh <%s> <%s>\n' "$NEW" "$OLD" > ../ledger.mailmap
python -m pip install git-filter-repo                   # or: uv tool install git-filter-repo
git filter-repo --mailmap ../ledger.mailmap --force
git log --all --format='%ae %ce' | sort | uniq -c      # expect only $NEW
# then compare `git log --reverse --format=%T <branch>` with the original repo's: must be identical
git config --global user.email "$NEW"                   # future commits
```
Documented alternative if git-filter-repo is unavailable (slower, deprecated by git itself):
`git filter-branch --env-filter 'if [ "$GIT_AUTHOR_EMAIL" = "<old>" ]; then GIT_AUTHOR_EMAIL="<new>"; fi;
if [ "$GIT_COMMITTER_EMAIL" = "<old>" ]; then GIT_COMMITTER_EMAIL="<new>"; fi' -- --all` (not run).

## 6. Step 0.3 identifier scan: exact commands (tested 2026-10-03)

Run in Git Bash from the repo root, with **your** identifier regex (extended regex; add `-i` to each grep for
case-insensitive). No output = no hit. Tested with a pattern that must hit (synthetic fixture text: hits in 5
files) and one that must not (no output); command C also reports objects it could not read instead of skipping them.

```bash
cd /d/PROJECTS/Ledger
PAT='<your identifier regex>'

# A. every text file at every commit reachable from any ref (exactly what a push sends)
git grep -I -l -E "$PAT" $(git rev-list --all) -- . | sed -E 's/^[0-9a-f]{40}://' | sort -u

# B. commit identities and messages
git log --all --format='%H%n%an <%ae>%n%cn <%ce>%n%B' | grep -n -E "$PAT"

# C. every object in the local store, reachable or not (strictest; prints HIT or READ-FAIL per object)
T=$(mktemp); git cat-file --batch-all-objects --batch-check='%(objectname) %(objecttype)' \
  | awk '$2=="blob"||$2=="commit"||$2=="tag"{print $1}' \
  | while read o; do if git cat-file -p "$o" > "$T" 2>/dev/null; then grep -qE "$PAT" "$T" && echo "HIT $o";
    else echo "READ-FAIL $o"; fi; done; rm -f "$T"
```
`git grep -I` skips binary files; C does not. During testing, one run of the original loop printed `fatal: unable
to stream` for one blob; the blob read fine on retry and `git fsck` was clean (transient, during low memory), which is
why C now reports READ-FAIL instead of hiding it. Run the same commands in the rewritten clone before any force push.
