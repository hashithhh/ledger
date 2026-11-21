# Release decisions (open-source publication)

Owner decisions for publishing this repository. Each row is dated; a changed decision gets a new row,
never an edit.

| ID | Date | Decision | Why | Consequence |
|---|---|---|---|---|
| D1 | 2026-11-12 | **No git history rewrite** for the public release. Future commits use the GitHub noreply address. | The pre-registration chain cites commit SHAs (5892565, 852e000, 192c251, df17324, ...); a rewrite would orphan them and break the claim that the registration is checkable from public history. A personal address in old commit metadata is normal for open source. | The personal address stays in old commits' metadata (accepted). The email-rewrite procedure in `docs/runbooks/first-push-and-ci.md` section 7a/7b is superseded and must not be run. Real secrets, if any were ever found, are rotated and removed in forward commits; the 2026-11-12 scan found none. |
