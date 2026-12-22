# Publish-readiness scan (H1) — 2026-10-02

Read-only. The working tree (252 non-ignored files) and **every blob reachable from any ref** (448 blobs) were
scanned at commit 5cb6362. This file reports pattern type, path, commit and count only. **No matched value is
reproduced here.** History was not rewritten.

## Secrets: none found

| Pattern | History | Working tree |
|---|---|---|
| Groq key (`gsk_…`) | 0 | 0 |
| Google/Gemini key (`AIza…`) | 0 | 0 |
| OpenAI/Anthropic-style (`sk-…`) | 0 | 0 |
| Private key block (`-----BEGIN … PRIVATE KEY-----`) | 0 | 0 |
| Literal Ledger API key (`ldg_…`, 20+ chars) | 0 | 0 |
| Generic 32+ char mixed-case+digit token (lock-file integrity/sha lines excluded) | 0 | 0 |
| `*_KEY/TOKEN/SECRET/PASSWORD` = literal | 4 in `docker-compose.yml` (2 versions; added c1837e9) | 2 in `docker-compose.yml` |
| Tracked `.env` / model weights (`.gguf`, `.bin`, `.safetensors`) | none tracked | none tracked |
| Blobs > 5 MB | none | none |

The `docker-compose.yml` hits are lines 9 and 25. Both read the password from `${LEDGER_DB_PASSWORD…}` with a
**local-development default** fallback (`:-…`). That is a dev default, not a leaked credential. Still, anyone who runs
compose without setting `LEDGER_DB_PASSWORD` gets that published default. Consider documenting that the variable
must be set outside local development.

The P0 identifier scrub (2026-09-30 history rewrite) was **not** re-checked here: its pattern list stays with the
owner. Run step 0.3 of `docs/runbooks/first-push-and-ci.md` before the first push.

## Personal data

| Finding | Where | Note |
|---|---|---|
| **Commit author email**: all 103 commits are authored as `hashithhh <personal gmail address>` | git metadata (every commit) | Publishing the history publishes this address. Rewriting authorship is the owner's call; this scan changed nothing. A GitHub noreply address for future commits avoids it going forward |
| Owner's name | `docs/results-ledger.md:25` (the vault's Crucible C4 quote), present in 15 historical versions since 79792e4 | copied verbatim from the vault; the owner decides whether it stays |
| Git user name | `BUILD_STATE.md:288` (a process-ownership note), 4 historical versions | same |
| "email" pattern | `docs/runbooks/first-push-and-ci.md` (`git@github.com:…` and `actions/…@v4` references) | false positives, not addresses |
| Phone-like numbers | 0 | |
| Test fixtures | 0 emails/phones in `tests/`, `web/`, `workloads/`, `probe/v3/data/` | fixtures are synthetic by construction (`scripts/make_synthetic_workload.py`, `probe/v3/make_turns.py`) |

`probe/data/turns.jsonl` (P0) is tracked and contains the owner-usage turns after the 2026-09-30 scrub; its
scrubbing was verified then against the owner's pattern list (BUILD_STATE A5: 0 hits), not re-verified here.

## .gitignore coverage

| Path class | Ignored? |
|---|---|
| `.env` | yes |
| `.env.*` variants (e.g. `.env.local`) | **no** (only `.env` exactly). Suggest `.env.*` plus `!.env.example` |
| `.venv/`, `probe/.venv/`, `web/node_modules/`, caches | yes |
| `probe/results/*`, `probe/v3/results/*` (calls/check logs), `probe/archive_v1/results/` | yes (reports un-ignored on purpose) |
| A repo-local `scratchpad/` | **no** (this session's scratchpad lives outside the repo, so nothing leaked) |
| Local model files (`*.gguf`, `*.safetensors`, `*.bin`) | **no** (none present; `probe/ollama/` holds only a Modelfile) |
| Coverage output (`.coverage`, `htmlcov/`, `web/coverage/`) | **no**. Relevant before running `pytest --cov` |

Nothing was changed: these are recommendations for the owner.

## LICENSE and package metadata

- `LICENSE`: Apache License 2.0 (full text); `pyproject.toml` `license = "Apache-2.0"`, matching.
- `pyproject.toml` has `name = "ledger-eval"`, `version = "0.1.0"`, `readme`, `requires-python >= 3.13`. It has **no
  `authors` and no `[project.urls]`**.
- **Overclaim in `pyproject.toml` `description`**: "deduplicated candidate cases". Dedup folding is OFF by default
  (ADR-017), and the structural and embedding dedup failed their kill threshold (L4, L4c). Suggested wording: "candidate
  cases with recorded signatures". Not changed by this read-only item.

## Historical scan of 2026-11-12

The local scan report at `scratchpad/publish-scan/report.md` records seven remote branch tips
and one additional local tip, `192c251`. Together they contained 184 reachable commits, including
181 reachable from remote refs. Gitleaks 8.30.1 used its default rules and scanned 182 commits
with patches. The other two were merges with empty combined diffs. The separate blob search
covered 981 blobs.

The two tracked generic-key hits were verified fixture digests. Six additional hits in the then
untracked Linux fixtures were also digests. Other findings included documented development
credentials, placeholders, historical author and committer metadata, local paths, hardware
identifiers and machine inventory. The scanner reported zero leaks in the 13 Actions run logs
available that day. The GHCR inventory could not be verified with the token used for the scan.

The owner-specific identifier list was unavailable. Issue #12 remains open for that search
against the tree, every ref and the Actions logs. These counts describe the 2026-11-12 scan.
