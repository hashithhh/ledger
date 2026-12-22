# Release check · 2026-12-14

**Automated checks pass on main `80a8e1e`.** Claude reran the test suites on the owner's machine with a real
PostgreSQL 16 (`postgres:16-alpine`) after Codex's sandbox run could not open sockets. The identifier review
below still needs the owner's own pattern list.

## Automated checks

| Check | Result | Command or scope |
|---|---|---|
| Main Python suite, including slow tests | **PASS** · 1,696 passed, 0 failed, 1 warning, 342.67 s | `LEDGER_TEST_DATABASE_URL=postgresql://ledger:…@127.0.0.1:55432/ledger_test .venv/bin/python -m pytest -q` |
| Probe and v3 tests | **PASS** · 141 passed, 9 skipped (v3 pacer fixtures need the local calls log), 15.15 s | `.venv/bin/python -m pytest -q probe/tests probe/v3/tests` |
| Web tests and build | **PASS** · 21 passed in 6 files; `vite build` OK | `npm ci && npm test && npm run build` in `web/` |
| Ruff 0.16.9 | **PASS** · 201 files, 0 diagnostics | `.venv/bin/ruff check . --show-files` for the count, then `.venv/bin/ruff check .` |
| Ruff format | **PASS** · 190 already formatted | `.venv/bin/ruff format --check src tests migrations` |
| Gitleaks 8.30.1 | **PASS** · 549 commits scanned, 32.50 MB, 0 leaks | `gitleaks version` and CI's `gitleaks git --config .gitleaks.toml --redact .` |
| Common identifiers | **REVIEW** · 7,440 matching lines in 41 tracked files, 0 in these two documents' added lines | Audit patterns and history checks below. Owner-specific search open. |

### Test accounting

Codex's first run in a sandbox without sockets reported 8 failures, 380 errors and 20 timeouts. All of
them came from denied sockets (PostgreSQL, loopback HTTP, D-Bus). The rerun above, on the same commit with
sockets, has no failures, so none of those were code defects.

## Identifier checks

Used the [public-release audit](release-readiness-audit.md#public-release-report-report-only-nothing-changed)
and [first-push section 6](../first-push-and-ci.md#6-step-03-identifier-scan-exact-commands-tested-2026-10-03).
The repository supplies search commands and public examples. Its private
owner pattern is a placeholder. The first four terms below come from audit
lines 132–135 and the local handle from line 137 at the tested revision.
The phone and email expressions are generic approximations. Matches include
documentation, evidence and repository references. Counts alone do not
identify leaks.

| Search | Matching lines | Files |
|---|---:|---:|
| Mail provider term | 3 | 2 |
| Name from audit | 1 | 1 |
| Unix home path prefix | 1 | 1 |
| Windows user path prefix | 8 | 6 |
| Phone-like ten-digit number | 10 | 8 |
| Local handle | 7,414 | 29 |
| Email-like string | 11 | 5 |

Counts overlap. Across **669** reachable commits, A found **42** distinct
paths and B found **1,687** metadata or message lines. C was restricted to
reachable objects with the excluded path removed. It found **754** hits in
**1,939** objects, **0** read failures. Unreachable blobs can have unknown
provenance and were left unread. The section 7c positive controls returned
10 paths for A and 15 lines for B.

```bash
audit=docs/review/release-readiness-audit.md
term() { sed -n "${1}p" "$audit" | cut -d'`' -f2; }
handle=$(sed -n '137p' "$audit" | cut -d'`' -f2)
patterns=("$(term 132)" "$(term 133)" "$(term 134)" "$(term 135 | sed 's/\\/\\\\/g')" '(^|[^[:alnum:]_.])[6-9][0-9]{9}([^[:alnum:]_.]|$)' "$handle" '[[:alnum:]_.+-]+@[[:alnum:].-]+\.[[:alpha:]]{2,}')
PAT=$(IFS='|'; echo "${patterns[*]}")
for p in "${patterns[@]}" "$PAT"; do
  git grep -I -E -c "$p" HEAD -- . ':(exclude)probe/candidates' |
    awk -F: '{n+=$NF} END{print n+0,NR}'
done
git grep -I -l -E "$PAT" $(git rev-list --all) -- . ':(exclude)probe/candidates' |
  sed -E 's/^[0-9a-f]{40}://' | sort -u | wc -l
git log --all --format='%H%n%an <%ae>%n%cn <%ce>%n%B' | grep -cE "$PAT"
git rev-list --objects --all -- . ':(exclude)probe/candidates' | cut -d' ' -f1 |
  git cat-file --batch-check='%(objectname) %(objecttype)' |
  awk '$2=="blob"||$2=="commit"||$2=="tag"{print $1}' >"$T/objs"
while read -r o; do
  if git cat-file -p "$o" >"$T/blob" 2>/dev/null; then
    grep -qE "$PAT" "$T/blob" && echo "HIT"
  else
    echo "READ-FAIL"
  fi
done <"$T/objs" | sort | uniq -c
# In the local commit copy, once for each document before committing
git diff --cached -U0 | grep '^+[^+]' | grep -cE "$PAT"
gitleaks git --pre-commit --redact --staged --verbose --config .gitleaks.toml
```

## Owner-only release steps

The [README checklist](../../../README.md#release-checklist) remains open.

1. Record real L2, L3 and L1 final measurements. Complete blind labelling,
   apply ADR-006a and resolve the [L1 final decisions](../../runbooks/L3-L1-final.md#owner-decisions-needed-before-l1-final).
   Keep the [December scope cuts](../../decisions/descope-2026-12-04.md) in place.
2. Complete issue #12 with the
   private pattern list against files, diffs, refs, metadata, local objects
   and Actions logs. Review local names and paths before publication.
   The [historical scan](publish-readiness-scan.md#historical-scan-of-2026-11-12)
   and [D1 acceptance of historical author emails](../../decisions/release.md)
   are already recorded. Leave history intact.
3. Review the remaining checks and make the repository public when ready.
   Visibility was unchanged.
