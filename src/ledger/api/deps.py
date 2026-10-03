"""Shared request dependencies: the database pool and API-key identity."""

from __future__ import annotations

from fastapi import HTTPException, Request

from ledger.auth import Identity, verify_key


def require_identity(request: Request) -> Identity:
    # DRAFT (Claude, draft/owner-fixes, finding I1) - owner must review and adopt.
    # Scheme: case-insensitive ("bearer" is accepted), per RFC 9110 section 11.1.
    # Token: exactly the key, never stripped. Whitespace is not part of a credential (the RFC 6750 b64token
    # charset has none) and a CR/LF in a field value must be rejected (RFC 9110 section 5.5), so a token with
    # leading, trailing or embedded whitespace is a 401.
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token or any(ch.isspace() for ch in token):
        raise HTTPException(401, detail="missing bearer API key", headers={"WWW-Authenticate": "Bearer"})
    with request.app.state.pool.connection() as conn:
        ident = verify_key(conn, token)
    if ident is None:
        raise HTTPException(401, detail="invalid or revoked API key", headers={"WWW-Authenticate": "Bearer"})
    return ident
