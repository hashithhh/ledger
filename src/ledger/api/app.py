"""FastAPI app factory. Uvicorn calls create_app() with no arguments (settings from env)."""

from __future__ import annotations

import hmac
import math
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import psycopg
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from psycopg_pool import PoolTimeout

from ledger.api import audit, eval_runs, ingest, performance, regressions, stats, turns
from ledger.config import Settings
from ledger.db import make_pool
from ledger.observability import EXCLUDED_PATHS, ApiMetrics, instrument_app, route_template

# The review queue loads only its own bundled script and stylesheet and calls only /v1 on this origin.
UI_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


def _renderable(value: Any) -> Any:
    """`value` with non-finite floats as their repr and strings made UTF-8 encodable (backslash escapes)."""
    if isinstance(value, float) and not math.isfinite(value):
        return repr(value)
    if isinstance(value, str):
        return value.encode("utf-8", "backslashreplace").decode("utf-8")
    if isinstance(value, dict):
        return {_renderable(k): _renderable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_renderable(v) for v in value]
    return value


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

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # DRAFT (Claude, draft/owner-fixes): FastAPI's default handler echoes each error's input, and a body
        # holding NaN/Infinity or a lone surrogate (which the schema now rejects) cannot be rendered as JSON,
        # so the 422 itself became a 500. Same shape as the default, with those values made renderable.
        return JSONResponse({"detail": _renderable(jsonable_encoder(exc.errors()))}, status_code=422)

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

    # Operational metrics (vault 4.17). Added last, so it is the outermost middleware and also
    # times requests the body bound rejects (411/413) under their real route template.
    metrics = ApiMetrics(lambda: getattr(app.state, "pool", None), timeout_s=settings.health_timeout_s)
    app.state.metrics = metrics

    @app.middleware("http")
    async def record_metrics(request: Request, call_next):
        if request.url.path in EXCLUDED_PATHS:
            return await call_next(request)
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            routed = getattr(request.scope.get("route"), "path", None)  # set by FastAPI when routed
            template = routed or route_template(app.router.routes, request.scope)
            metrics.observe(template, request.method, status, time.perf_counter() - start)

    expected_auth = f"Bearer {settings.metrics_token}".encode() if settings.metrics_token else None

    @app.get("/metrics", include_in_schema=False)
    def prometheus_metrics(request: Request) -> Response:
        if expected_auth is not None:
            given = request.headers.get("authorization", "").encode("utf-8", "surrogateescape")
            if not hmac.compare_digest(given, expected_auth):
                return JSONResponse({"detail": "metrics token required"}, status_code=401)
        return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)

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
    performance.install(app)
    ui = Path(settings.ui_dir)
    if (ui / "index.html").is_file():  # the review queue (vault 3.5); absent in API-only builds
        app.mount("/ui", StaticFiles(directory=ui, html=True), name="ui")
    instrument_app(app)  # no-op unless OTEL_EXPORTER_OTLP_ENDPOINT is set (vault 4.16)
    return app
