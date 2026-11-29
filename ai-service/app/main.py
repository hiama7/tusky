"""The FastAPI application. Internal only: put nothing public in front of it."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api import ai_routes, analysis_routes, data_routes, news_routes
from .core.config import Settings, load_settings
from .core.gate import Gate
from .core.logging import configure_logging
from .database.connection import Database

log = logging.getLogger("tusky_ai")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    configure_logging(settings.log_level)
    url = settings.database_url.get_secret_value() if settings.database_url else None
    database = Database(url)
    writing = Database(url, max_size=2, read_only=False)  # for stored analyses only

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        database.close()
        writing.close()

    # no interactive docs or schema: the only caller is our own backend
    app = FastAPI(title="TUSKY AI", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(Gate, expected=settings.service_token.get_secret_value() if settings.service_token else "")
    app.state.settings = settings
    app.state.database = database
    app.state.store = writing
    app.include_router(ai_routes.router)
    app.include_router(data_routes.router)
    app.include_router(news_routes.router)
    app.include_router(analysis_routes.router)

    @app.get("/health")
    def liveness() -> dict[str, str]:
        return {"status": "ok"}

    @app.exception_handler(Exception)
    def unexpected(request: Request, err: Exception) -> JSONResponse:
        log.error("unhandled error on %s %s", request.method, request.url.path, exc_info=err)
        return JSONResponse({"detail": "Internal error"}, status_code=500)

    return app
