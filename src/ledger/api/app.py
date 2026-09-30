"""FastAPI app factory. Uvicorn calls create_app() with no arguments (settings from env)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg_pool import PoolTimeout

from ledger.api import audit, eval_runs, ingest, regressions, stats, turns
from ledger.config import Settings
from ledger.db import make_pool

# The review queue loads only its own bundled script and stylesheet and calls only /v1 on this origin.
UI_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = make_pool(settings)
        pool.open(wait=False)
        app.state.pool = pool
        app.state.settings = settings
        try:
            yield
        finally:
            pool.close()

    app = FastAPI(title="Ledger", version="0.1.0", lifespan=lifespan)

    @app.middleware("http")
    async def bound_request_body(request: Request, call_next):
        # Bounded ingest: reject oversized bodies before they are read or parsed.
        if request.method in ("POST", "PUT", "PATCH"):
            length = request.headers.get("content-length")
            if length is None:
                return JSONResponse({"detail": "Content-Length required"}, status_code=411)
            if not length.isdigit() or int(length) > settings.max_body_bytes:
                return JSONResponse(
                    {"detail": f"request body exceeds {settings.max_body_bytes} bytes"}, status_code=413
                )
        return await call_next(request)

    @app.middleware("http")
    async def ui_security_headers(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/ui"):
            response.headers["Content-Security-Policy"] = UI_CSP
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/healthz")
    def healthz(request: Request) -> JSONResponse:
        try:
            with request.app.state.pool.connection(timeout=settings.health_timeout_s) as conn:
                conn.execute("SELECT 1")
        except (PoolTimeout, psycopg.Error):
            return JSONResponse({"status": "unavailable", "db": "unreachable"}, status_code=503)
        return JSONResponse({"status": "ok", "db": "ok"})

    app.include_router(ingest.router)
    app.include_router(stats.router)
    app.include_router(turns.router)
    app.include_router(regressions.router)
    app.include_router(audit.router)
    app.include_router(eval_runs.router)
    ui = Path(settings.ui_dir)
    if (ui / "index.html").is_file():  # the review queue (vault 3.5); absent in API-only builds
        app.mount("/ui", StaticFiles(directory=ui, html=True), name="ui")
    return app
