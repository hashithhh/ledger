"""Shared request dependencies: the database pool and API-key identity."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, HTTPException, Request

from ledger.auth import Identity, verify_key


def require_identity(request: Request) -> Identity:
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


def require(*scopes: str) -> Callable[..., Identity]:
    """A dependency that also checks the key's role (ADR-024): 403 unless it holds one of `scopes`."""

    def check(ident: Identity = Depends(require_identity)) -> Identity:  # noqa: B008
        if not ident.may(*scopes):
            raise HTTPException(
                403,
                detail={
                    "error": "role_not_allowed",
                    "role": ident.role,
                    "message": f"a key with the role {ident.role!r} cannot do this; "
                    f"it needs {' or '.join(scopes)} access",
                },
            )
        return ident

    return check


ingest_access = require("ingest")
gate_access = require("gate")
read_access = require("read")
review_access = require("review")
run_access = require("gate", "read")  # reading a gate run: CI polls it, a reviewer looks at it
