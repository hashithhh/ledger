# ADR-024: API keys have a role

**Status: accepted, 2026-12-22.** Narrows "per-project API keys only" from the original scope: still no
users, sessions or single sign-on.

## Problem

Ledger's main promise is that a person approves every test in the suite (ADR-001, ADR-005). The code
checked only that a request carried *some* key of the project. The key inside the agent, and the key
stored in CI, could both approve cases. A compromised CI job, or an agent that found its own key, could
write the tests it is judged by. The audit log would have recorded it, but nothing would have stopped it.

## Decision

Every key has one role, set when it is issued and never changed.

| Role | Can do | Given to |
|---|---|---|
| `agent` | Send traces | The running agent |
| `ci` | Start a gate run, post results, read runs | The CI job |
| `reviewer` | Read cases, turns, statistics and the audit log; promote or discard | A person |
| `full` | Everything | Local trials, and every key made before this change |

A request outside the role gets `403 role_not_allowed`, naming the role and the access it lacks. The
agent's key cannot read anything back, so a leaked one does not expose stored conversations.

`tests/test_key_roles.py` sends every route a request from every role. It also compares its list with the
routes the API really serves, so a new route cannot be added without deciding who may use it.

## Why `full` is still the default

Existing scripts and keys keep working. Issuing a `full` key prints a note saying it can approve cases.

## Alternatives

- **User accounts with permissions.** Too much for a self-hosted service with one team, and it would still
  need machine keys.
- **Signed approvals.** Stronger, because the server itself could not forge one. Worth doing if Ledger is
  ever run by someone the reviewers do not trust.

## Limits

- A role says which *key* approved a case, not which *person*. Give each reviewer their own key.
- Anyone who can run the admin command or reach the database is outside this protection.
