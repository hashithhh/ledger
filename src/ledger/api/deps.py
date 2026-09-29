"""Shared request dependencies: the database pool and API-key identity."""

from __future__ import annotations

from fastapi import HTTPException, Request

from ledger.auth import Identity, verify_key


def require_identity(request: Request) -> Identity:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, detail="missing bearer API key", headers={"WWW-Authenticate": "Bearer"})
    with request.app.state.pool.connection() as conn:
        ident = verify_key(conn, token.strip())
    if ident is None:
        raise HTTPException(401, detail="invalid or revoked API key", headers={"WWW-Authenticate": "Bearer"})
    return ident
