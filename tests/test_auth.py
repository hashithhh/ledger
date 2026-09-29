"""Per-project API keys: random, high-entropy, stored only as SHA-256, compared in constant time."""

import hashlib

import psycopg
import pytest

from ledger.auth import create_api_key, generate_key, hash_key, verify_key


def test_generated_keys_are_unique_and_high_entropy():
    keys = {generate_key()[0] for _ in range(200)}
    assert len(keys) == 200
    k, prefix = generate_key()
    assert k.startswith(f"ldg_{prefix}_") and len(k.split("_")[2]) >= 43  # >= 256 bits base64url


def test_hash_is_sha256_of_the_full_key():
    k, _ = generate_key()
    assert hash_key(k) == hashlib.sha256(k.encode()).digest()


def test_plaintext_is_never_stored(db_url):
    with psycopg.connect(db_url) as conn:
        pid = conn.execute("INSERT INTO projects (name) VALUES ('p') RETURNING id").fetchone()[0]
        key = create_api_key(conn, pid, "ci")
        blob = conn.execute("SELECT row_to_json(k)::text FROM api_keys k").fetchone()[0]
    assert key.split("_")[2] not in blob


def test_verify_returns_project_and_label(db_url):
    with psycopg.connect(db_url) as conn:
        pid = conn.execute(
            "INSERT INTO projects (name, store_content) VALUES ('p', true) RETURNING id"
        ).fetchone()[0]
        key = create_api_key(conn, pid, "reviewer-1")
        ident = verify_key(conn, key)
    assert ident is not None
    assert (ident.project_id, ident.project_name, ident.label, ident.store_content) == (
        pid,
        "p",
        "reviewer-1",
        True,
    )


@pytest.mark.parametrize(
    "mangle",
    [lambda k: k + "x", lambda k: k[:-1], lambda k: "ldg_nope_nope", lambda k: "", lambda k: "garbage"],
)
def test_verify_rejects_wrong_keys(db_url, mangle):
    with psycopg.connect(db_url) as conn:
        pid = conn.execute("INSERT INTO projects (name) VALUES ('p') RETURNING id").fetchone()[0]
        key = create_api_key(conn, pid, "ci")
        assert verify_key(conn, mangle(key)) is None


def test_revoked_key_is_rejected(db_url):
    with psycopg.connect(db_url) as conn:
        pid = conn.execute("INSERT INTO projects (name) VALUES ('p') RETURNING id").fetchone()[0]
        key = create_api_key(conn, pid, "ci")
        conn.execute("UPDATE api_keys SET revoked_at = now()")
        assert verify_key(conn, key) is None
