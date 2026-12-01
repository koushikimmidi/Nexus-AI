"""FastAPI application factory."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import __version__
from app.api import (
    auth,
    broker,
    data,
    fundamentals,
    graph,
    learning,
    live,
    market,
    metrics,
    news,
    paper,
    reports,
    research,
    risk,
    strategies,
    system,
)
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger

log = get_logger(__name__)

CSRF_HEADER = "x-nexus-request"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    configure_logging(s.log_level, s.log_json)
    log.info("api.start", env=s.env, version=__version__)
    yield
    log.info("api.stop")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="NEXUS AI", version=__version__, lifespan=lifespan, docs_url="/api/docs",
                  openapi_url="/api/openapi.json", redoc_url=None)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["content-type", CSRF_HEADER],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        # Defence in depth on top of SameSite=Strict: state-changing calls must carry a custom header,
        # which a cross-site form or image tag cannot set.
        if request.method not in _SAFE_METHODS and request.headers.get(CSRF_HEADER) != "1":
            return JSONResponse({"detail": f"missing {CSRF_HEADER} header"}, status_code=403)
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        structlog.contextvars.bind_contextvars(request_id=request_id, path=request.url.path)
        try:
            response = await call_next(request)
        finally:
            structlog.contextvars.clear_contextvars()
        response.headers["x-request-id"] = request_id
        return response

    app.include_router(system.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(broker.router, prefix="/api")
    app.include_router(data.router, prefix="/api")
    app.include_router(market.router, prefix="/api")
    app.include_router(strategies.router, prefix="/api")
    app.include_router(risk.router, prefix="/api")
    app.include_router(paper.router, prefix="/api")
    app.include_router(research.router, prefix="/api")
    app.include_router(fundamentals.router, prefix="/api")
    app.include_router(news.router, prefix="/api")
    app.include_router(graph.router, prefix="/api")
    app.include_router(reports.router, prefix="/api")
    app.include_router(learning.router, prefix="/api")
    app.include_router(metrics.router, prefix="/api")
    app.include_router(live.router, prefix="/api")
    return app


app = create_app()
