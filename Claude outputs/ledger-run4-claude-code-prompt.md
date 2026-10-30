# Ledger — Run 4: Claude Code prompt

Paste everything below the line as the first message in a Claude Code session opened in `D:\PROJECTS\Ledger`.

---

## Role and context

I'm finishing **Ledger** (self-hostable trace-to-regression service). Read first, in this order: `BUILD_STATE.md` (the "PHASE 2 completed" section), `docs/review/c-review-findings.md`, `docs/review/publish-readiness-scan.md`, `docs/runbooks/first-push-and-ci.md`. If anything here contradicts the repo, stop and tell me.

State: 530 passed / 12 failed. The 12 failures are intentional review findings in MY owner modules (schema 9, ingest-auth 3). **They are not yours to fix.** This run is the non-owner work that unblocks the first push.

## Standing rules (unchanged)

1. Owner modules (`identity.py`, `schema.py`, `api/ingest.py`, `queue.py`, `scorers/base.py`) and their frozen/review tests: **read-only for you.** No placeholders, no edits to tests.
2. Never change Nexus application code.
3. Verify, don't assume. Versions, flags, limits: check, or mark `UNVERIFIED`.
4. Never present exploratory or synthetic results as validation. Report numbers as measured, with caveats.
5. Memory gate: this machine is tight. Docker Desktop + WSL are capped at 2 GB by `%UserProfile%\.wslconfig` (leave it). Run Docker-dependent steps one at a time, quit Docker and `wsl --shutdown` when done, never run local-model calls and Docker together.
6. Push back if something is wrong or infeasible.

## Tasks (in order; report after each)

### 1. Commit the hygiene edits already in the working tree
`.gitignore` (adds `.env.*` with `!.env.example`, coverage output, model files, `scratchpad/`) and the `pyproject.toml` description change ("candidate cases with recorded signatures"). Review the diff, commit as one commit. Do NOT touch authorship or rewrite history: the author-email decision is mine and is not made yet. A stale `.git/index.lock` may exist; check that no git process is running before removing it, and tell me.

### 2. CI reference run
Run `pytest -m "not slow"` (this is what CI runs) and the web checks (`tsc --noEmit`, Vitest, `vite build`). Record the exact counts in `BUILD_STATE.md` as the local reference for L6. Expect the 12 owner failures; list them by test id and confirm no OTHER failure exists.

### 3. Verify the GitHub Action versions (UNVERIFIED list in `first-push-and-ci.md`)
For every `uses:` reference in `.github/workflows/ci.yml`, `action.yml` and `docs/examples/ledger-gate.yml`, check the real latest major version from the action's own releases page (primary source, not memory). Fix only references that are provably wrong or non-existent, and say what you checked. Consider pinning to commit SHAs but do not do it without telling me which and why.

### 4. Groq comparator — diagnose first, then finish if safe
267/660 calls are done; a 429 of unknown type stopped it (393 left). Before any call:
- Identify the 429 type from the logged response (rate limit per minute vs per day vs tokens). Report it.
- Check the logged `retry-after` / rate-limit headers; compute a call pacing that stays under the limit.
- Resume ONLY via the existing resume path (never duplicate a completed key), with a pacing guard and a hard stop on repeated 429s. The frozen pre-registration (df17324) must not change.
- If the limit is a daily cap that cannot finish the run, stop and tell me how far it can get. Label any partial result incomplete in the report.
Groq is a comparator only (ADR-006); it must not change any decision. Free-tier key is mine; don't comment on it.

### 5. Prepare, don't execute, two decisions
- Draft ADR-006a as PROPOSED in its current form with an explicit "provisional until L3" section (L1b ARM 1 PASS was on 30 templated synthetic turns, no labels, σ is noise not correctness). Do not mark it Accepted.
- Write a short note on the Nexus `tool_calls=[]` gap options (read `docs/notes/nexus-tool-call-gap.md`): what each option costs the L2 run and the CI gate, and your recommendation. Do not change Nexus.

### 6. Update records
Update `BUILD_STATE.md` and `docs/results-ledger.md` with what ran and what did not. Numbers only as measured.

## Do NOT do in this run
Rewrite any owner module; edit review tests; rewrite git history or authorship; push anything; start L2 or L3; accept any ADR.

## Review mode (for later in this session, only when I say so)
When I say "review <module>": run `python scripts/owner_check.py <module>`, read my diff, and report correctness issues, races, missed edge cases from the contract sheet, and anything I couldn't explain cold. **Findings only, no replacement code.**

## Definition of done
1. Hygiene commit exists, history untouched.
2. Local `pytest -m "not slow"` and web counts recorded; the only failures are the 12 owner findings.
3. Every action reference checked against a primary source, with the evidence listed.
4. Groq: the 429 type reported; either finished (660/660) or stopped with an explicit reason and count.
5. ADR-006a (PROPOSED) and the Nexus gap note written.
6. Reply with: what you did, what you verified by running it, what you **couldn't** verify, and every judgement call I should overrule.

## First action
Check memory (available RAM) and `git status`, report both, then start task 1.
