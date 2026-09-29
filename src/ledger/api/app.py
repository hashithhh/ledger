"""FastAPI app factory. Uvicorn calls create_app() with no arguments (settings from env)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout

from ledger.config import Settings
from ledger.db import make_pool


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

    @app.get("/healthz")
    def healthz(request: Request) -> JSONResponse:
        try:
            with request.app.state.pool.connection(timeout=settings.health_timeout_s) as conn:
                conn.execute("SELECT 1")
        except (PoolTimeout, psycopg.Error):
            return JSONResponse({"status": "unavailable", "db": "unreachable"}, status_code=503)
        return JSONResponse({"status": "ok", "db": "ok"})

    return app
