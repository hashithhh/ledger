"""Per-project API keys.

Keys are random (256 bits), shown once at creation, and stored only as SHA-256. Lookup is by a
non-secret 8-hex prefix; the hash comparison is constant-time. The key's label is the audit-log
actor. The project is always derived from the key, never from the request body.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass

import psycopg

KEY_RE = re.compile(r"^ldg_([0-9a-f]{8})_([0-9a-f]{64})$")


@dataclass(frozen=True)
class Identity:
    key_id: int
    project_id: int
    project_name: str
    label: str
    store_content: bool


def generate_key() -> tuple[str, str]:
    """Return (plaintext key, public prefix)."""
    prefix = secrets.token_hex(4)
    return f"ldg_{prefix}_{secrets.token_hex(32)}", prefix


def hash_key(key: str) -> bytes:
    return hashlib.sha256(key.encode("utf-8")).digest()


def create_api_key(conn: psycopg.Connection, project_id: int, label: str) -> str:
    key, prefix = generate_key()
    conn.execute(
        "INSERT INTO api_keys (project_id, label, key_prefix, key_hash) VALUES (%s, %s, %s, %s)",
        (project_id, label, prefix, hash_key(key)),
    )
    return key


def verify_key(conn: psycopg.Connection, presented: str | None) -> Identity | None:
    m = KEY_RE.match(presented or "")
    if not m:
        return None
    digest = hash_key(presented)  # type: ignore[arg-type]
    rows = conn.execute(
        "SELECT k.id, k.key_hash, p.id, p.name, k.label, p.store_content "
        "FROM api_keys k JOIN projects p ON p.id = k.project_id "
        "WHERE k.key_prefix = %s AND k.revoked_at IS NULL",
        (m.group(1),),
    ).fetchall()
    found = None
    for key_id, stored, pid, pname, label, store_content in rows:
        if hmac.compare_digest(bytes(stored), digest):
            found = Identity(key_id, pid, pname, label, store_content)
    return found
