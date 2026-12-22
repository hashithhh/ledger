"""Operator bootstrap: `ledger-entrypoint admin <command>` (direct database access).

    create-project NAME [--content POLICY] [--reason R]
    set-content PROJECT POLICY --reason R   POLICY: never (default) | scored | 30d | 12h | forever (ADR-025)
    erase-trace PROJECT TRACE_ID --reason R erases one conversation now, and any case made from it
    upgrade-cases PROJECT FROM TO --reason R
                                            judge the suite with a new scorer version from now on (ADR-026)
    issue-key PROJECT LABEL --role ROLE --reason R
                                            prints the key once, to stdout; ROLE is agent (send traces),
                                            ci (run the gate), reviewer (read and decide cases) or full
    revoke-key PROJECT LABEL --reason R
    list-keys PROJECT

Every change is written to audit_log in the same transaction, attributed to the reserved actor
`admin:cli` (key labels cannot contain ':'). Keys are never stored or logged in plaintext.
"""

from __future__ import annotations

import argparse
import re
import sys

import psycopg
from psycopg.types.json import Jsonb

from ledger.auth import ROLES, create_api_key
from ledger.retention import erase_trace, parse_policy, policy_text

ADMIN_ACTOR = "admin:cli"
LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")


class AdminError(Exception):
    """An operator mistake with a message fit to print."""


def _audit(conn, project_id: int, action: str, subject: str, reason: str, details: dict) -> None:
    conn.execute(
        "INSERT INTO audit_log (project_id, actor, action, subject, reason, details) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (project_id, ADMIN_ACTOR, action, subject, reason, Jsonb(details)),
    )


def _project_id(conn, name: str) -> int:
    row = conn.execute("SELECT id FROM projects WHERE name = %s", (name,)).fetchone()
    if row is None:
        raise AdminError(f"no project named {name!r}")
    return row[0]


def _require_reason(reason: str) -> str:
    if not reason or not reason.strip():
        raise AdminError("a non-blank --reason is required")
    return reason.strip()


def _policy(text: str) -> tuple[bool, int | None]:
    try:
        return parse_policy(text)
    except ValueError as exc:
        raise AdminError(str(exc)) from None


def create_project(
    conn: psycopg.Connection,
    name: str,
    store_content: bool = False,
    reason: str = "created via admin CLI",
    content: str | None = None,
) -> int:
    """`content` is a policy (ledger.retention); without it, store_content means forever or never."""
    reason = _require_reason(reason)
    store, ttl = _policy(content or ("forever" if store_content else "never"))
    try:
        with conn.transaction():
            pid = conn.execute(
                "INSERT INTO projects (name, store_content, content_ttl_s) VALUES (%s, %s, %s) RETURNING id",
                (name, store, ttl),
            ).fetchone()[0]
            details = {"store_content": store, "content": policy_text(store, ttl)}
            _audit(conn, pid, "project.create", f"project:{name}", reason, details)
    except psycopg.errors.UniqueViolation:
        raise AdminError(f"project {name!r} already exists") from None
    except psycopg.errors.CheckViolation:
        raise AdminError(f"invalid project name {name!r}: use [a-z0-9][a-z0-9_-]{{0,63}}") from None
    return pid


def set_content(conn: psycopg.Connection, project: str, policy: str, reason: str) -> str:
    """Change a project's content policy. Returns the old one. Applies to content already stored too."""
    reason = _require_reason(reason)
    store, ttl = _policy(policy)
    with conn.transaction():
        pid = _project_id(conn, project)
        old = policy_text(
            *conn.execute(
                "SELECT store_content, content_ttl_s FROM projects WHERE id = %s FOR UPDATE", (pid,)
            ).fetchone()
        )
        conn.execute(
            "UPDATE projects SET store_content = %s, content_ttl_s = %s WHERE id = %s", (store, ttl, pid)
        )
        details = {"from": old, "to": policy_text(store, ttl)}
        _audit(conn, pid, "project.content", f"project:{project}", reason, details)
    return old


def erase(conn: psycopg.Connection, project: str, trace_id: str, reason: str) -> dict:
    reason = _require_reason(reason)
    with conn.transaction():
        pid = _project_id(conn, project)
        try:
            counts = erase_trace(conn, pid, trace_id, ADMIN_ACTOR, reason)
        except LookupError:
            raise AdminError(f"no trace {trace_id!r} in {project!r}") from None
        _audit(conn, pid, "trace.erase", f"trace:{trace_id}", reason, counts)
    return counts


def upgrade_cases(conn: psycopg.Connection, project: str, old: str, new: str, reason: str) -> int:
    """Pin the promoted cases of one scorer version to another. Returns how many changed.

    Runs already started keep their own copy of the version. The case's snapshot still records the version
    that found the failure.
    """
    reason = _require_reason(reason)
    if old == new or old.split("/")[0] != new.split("/")[0] or "/" not in new:
        raise AdminError(f"{old!r} -> {new!r} is not an upgrade of the same scorer")
    with conn.transaction():
        pid = _project_id(conn, project)
        changed = conn.execute(
            "UPDATE cases SET scorer_version = %s "
            "WHERE project_id = %s AND state = 'promoted' AND scorer_version = %s",
            (new, pid, old),
        ).rowcount
        if not changed:
            found = conn.execute(
                "SELECT DISTINCT scorer_version FROM cases WHERE project_id = %s AND state = 'promoted' "
                "ORDER BY 1",
                (pid,),
            ).fetchall()
            have = ", ".join(r[0] for r in found) or "none"
            raise AdminError(f"no promoted case in {project!r} uses {old!r}; versions in use: {have}")
        details = {"from": old, "to": new, "cases": changed}
        _audit(conn, pid, "case.upgrade", f"scorer:{old.split('/')[0]}", reason, details)
    return changed


def issue_key(conn: psycopg.Connection, project: str, label: str, reason: str, role: str = "full") -> str:
    """Create a key; the plaintext is returned once and never stored."""
    reason = _require_reason(reason)
    if not LABEL_RE.match(label):
        raise AdminError(
            f"invalid key label {label!r}: use [a-z0-9][a-z0-9_.-]{{0,63}} (it is the audit actor)"
        )
    if role not in ROLES:
        raise AdminError(f"unknown role {role!r}; use one of {', '.join(ROLES)}")
    try:
        with conn.transaction():
            pid = _project_id(conn, project)
            key = create_api_key(conn, pid, label, role)
            details = {"key_prefix": key.split("_")[1], "role": role}
            _audit(conn, pid, "key.create", f"key:{label}", reason, details)
    except psycopg.errors.UniqueViolation:
        raise AdminError(
            f"key label {label!r} already exists in {project!r} (labels are never reused)"
        ) from None
    return key


def revoke_key(conn: psycopg.Connection, project: str, label: str, reason: str) -> None:
    reason = _require_reason(reason)
    with conn.transaction():
        pid = _project_id(conn, project)
        row = conn.execute(
            "SELECT id, revoked_at FROM api_keys WHERE project_id = %s AND label = %s FOR UPDATE",
            (pid, label),
        ).fetchone()
        if row is None:
            raise AdminError(f"no key labelled {label!r} in {project!r}")
        if row[1] is not None:
            raise AdminError(f"key {label!r} is already revoked")
        conn.execute("UPDATE api_keys SET revoked_at = now() WHERE id = %s", (row[0],))
        _audit(conn, pid, "key.revoke", f"key:{label}", reason, {})


def list_keys(conn: psycopg.Connection, project: str) -> list[dict]:
    pid = _project_id(conn, project)
    rows = conn.execute(
        "SELECT label, key_prefix, created_at, revoked_at IS NOT NULL, role FROM api_keys "
        "WHERE project_id = %s ORDER BY label",
        (pid,),
    ).fetchall()
    keys = ("label", "key_prefix", "created_at", "revoked", "role")
    return [dict(zip(keys, r, strict=True)) for r in rows]


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ledger-entrypoint admin", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-project")
    c.add_argument("name")
    how = c.add_mutually_exclusive_group()
    how.add_argument("--content", help="never (default), scored, 30d, 12h or forever (ADR-025)")
    how.add_argument("--store-content", action="store_true", help="the same as --content forever")
    c.add_argument("--reason", default="created via admin CLI")
    t = sub.add_parser("set-content")
    t.add_argument("project")
    t.add_argument("policy")
    t.add_argument("--reason", required=True)
    e = sub.add_parser("erase-trace")
    e.add_argument("project")
    e.add_argument("trace_id")
    e.add_argument("--reason", required=True)
    u = sub.add_parser("upgrade-cases")
    u.add_argument("project")
    u.add_argument("old", metavar="FROM")
    u.add_argument("new", metavar="TO")
    u.add_argument("--reason", required=True)
    k = sub.add_parser("issue-key")
    k.add_argument("project")
    k.add_argument("label")
    k.add_argument("--role", choices=tuple(ROLES), default="full", help="what the key may do (ADR-024)")
    k.add_argument("--reason", required=True)
    r = sub.add_parser("revoke-key")
    r.add_argument("project")
    r.add_argument("label")
    r.add_argument("--reason", required=True)
    s = sub.add_parser("list-keys")
    s.add_argument("project")
    return p


def main(argv: list[str] | None = None) -> int:
    from ledger.config import Settings

    args = _parser().parse_args(argv)
    try:
        with psycopg.connect(Settings.from_env().database_url, autocommit=True, connect_timeout=5) as conn:
            if args.cmd == "create-project":
                policy = args.content or ("forever" if args.store_content else "never")
                pid = create_project(conn, args.name, reason=args.reason, content=policy)
                print(f"created project {args.name!r} (id {pid}, content kept: {policy})")
            elif args.cmd == "set-content":
                old = set_content(conn, args.project, args.policy, args.reason)
                print(f"content policy of {args.project!r}: {old} -> {args.policy}")
            elif args.cmd == "erase-trace":
                n = erase(conn, args.project, args.trace_id, args.reason)
                print(
                    f"erased {args.trace_id!r}: {n['turns']} turn(s), {n['gate_replays']} gate replay(s), "
                    f"{n['cases_withdrawn']} case(s) taken out of review or the suite"
                )
            elif args.cmd == "upgrade-cases":
                n = upgrade_cases(conn, args.project, args.old, args.new, args.reason)
                print(f"{n} case(s) now use {args.new}. Run the gate on the unchanged agent: it should pass.")
            elif args.cmd == "issue-key":
                key = issue_key(conn, args.project, args.label, args.reason, args.role)
                print(key)
                print(f"key {args.label!r} for {args.project!r}: shown once, store it now", file=sys.stderr)
                if args.role == "full":
                    print(
                        "note: a full key can also approve cases. Give an agent or a CI job its own "
                        "--role agent or --role ci key.",
                        file=sys.stderr,
                    )
            elif args.cmd == "revoke-key":
                revoke_key(conn, args.project, args.label, args.reason)
                print(f"revoked key {args.label!r} in {args.project!r}")
            else:
                for row in list_keys(conn, args.project):
                    state = "revoked" if row["revoked"] else "active"
                    created = f"{row['created_at']:%Y-%m-%d}"
                    print(f"{row['label']}\t{row['role']}\tldg_{row['key_prefix']}_…\t{state}\t{created}")
    except AdminError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
