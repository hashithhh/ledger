# Owner identifier scan · 2026-12-14

Run by Claude on the owner's machine after the repository went public, at `main` e8df2d6 with every remote
branch and every pull-request head fetched (`refs/heads/*`, `refs/pull/*/head`): **675 commits**.

The search terms are the owner's own identifiers. They are **not written here**, because this report is
public. They are four terms: two parts of the owner's legal name, the owner's display handle on claude.ai,
and the owner's Linux home path.

| Term | Commit contents (distinct paths, all commits) | Commit metadata lines (author, committer, message) |
|---|---:|---:|
| T1 (name part) | 0 | 0 |
| T2 (name part) | 0 | 0 |
| T3 (display handle) | 0 | 0 |
| T4 (home path) | 0 | 0 |

Gitleaks 8.30.1 (`gitleaks git --config .gitleaks.toml --redact .`) scanned 553 commits and found **0 leaks**.

```bash
git fetch origin '+refs/heads/*:refs/remotes/origin/*' '+refs/pull/*/head:refs/remotes/pr/*'
git rev-list --all | wc -l
git grep -I -i -l -F -- "$TERM" $(git rev-list --all) | sed -E 's/^[0-9a-f]{40}://' | sort -u | wc -l
git log --all --format='%an %ae %cn %ce %B' | grep -ci -F -- "$TERM"
```

## Limits

- Four terms only. It is not the owner's full pattern list from [issue #12](https://github.com/hashithhh/ledger/issues/12),
  so that issue stays open and the README checkbox stays unticked.
- Commit metadata still carries the GitHub handle and the handle-based addresses accepted in
  [release decision D1](../../decisions/release.md). This scan did not look for those.
- Unreachable objects, issues, PR comments and Actions logs were not searched.
