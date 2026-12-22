"""Per-project API keys.

Keys are random (256 bits), shown once at creation, and stored only as SHA-256. Lookup is by a
non-secret 8-hex prefix; the hash comparison is constant-time. The key's label is the audit-log
actor. The project is always derived from the key, never from the request body.

A key's role limits what it can do (ADR-024). The agent sends traces, CI runs the gate, a reviewer reads
cases and decides them. Only `full` and `reviewer` keys can put a case into the suite.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass

import psycopg

KEY_RE = re.compile(r"^ldg_([0-9a-f]{8})_([0-9a-f]{64})$")

# What each role may do. `gate` is running evaluations; `read` is seeing cases, turns and the audit log.
ROLES: dict[str, frozenset[str]] = {
    "full": frozenset({"ingest", "gate", "read", "review"}),
    "agent": frozenset({"ingest"}),
    "ci": frozenset({"gate"}),
    "reviewer": frozenset({"read", "review"}),
}


@dataclass(frozen=True)
class Identity:
    key_id: int
    project_id: int
    project_name: str
    label: str
    store_content: bool
    role: str = "full"

    def may(self, *scopes: str) -> bool:
        """True if the role holds any of `scopes`. An unknown role holds none."""
        return not ROLES.get(self.role, frozenset()).isdisjoint(scopes)


def generate_key() -> tuple[str, str]:
    """Return (plaintext key, public prefix)."""
    prefix = secrets.token_hex(4)
    return f"ldg_{prefix}_{secrets.token_hex(32)}", prefix


def hash_key(key: str) -> bytes:
    return hashlib.sha256(key.encode("utf-8")).digest()


def create_api_key(conn: psycopg.Connection, project_id: int, label: str, role: str = "full") -> str:
    key, prefix = generate_key()
    conn.execute(
        "INSERT INTO api_keys (project_id, label, key_prefix, key_hash, role) VALUES (%s, %s, %s, %s, %s)",
        (project_id, label, prefix, hash_key(key), role),
    )
    return key


def verify_key(conn: psycopg.Connection, presented: str | None) -> Identity | None:
    m = KEY_RE.match(presented or "")
    if not m:
        return None
    digest = hash_key(presented)  # type: ignore[arg-type]
    rows = conn.execute(
        "SELECT k.id, k.key_hash, p.id, p.name, k.label, p.store_content, k.role "
        "FROM api_keys k JOIN projects p ON p.id = k.project_id "
        "WHERE k.key_prefix = %s AND k.revoked_at IS NULL",
        (m.group(1),),
    ).fetchall()
    found = None
    for key_id, stored, pid, pname, label, store_content, role in rows:
        if hmac.compare_digest(bytes(stored), digest):
            found = Identity(key_id, pid, pname, label, store_content, role)
    return found
