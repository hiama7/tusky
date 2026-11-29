"""The FastAPI application. Internal only: put nothing public in front of it."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api import ai_routes
from .core.config import Settings, load_settings
from .core.logging import configure_logging

log = logging.getLogger("tusky_ai")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    configure_logging(settings.log_level)
    # no interactive docs or schema: the only caller is our own backend
    app = FastAPI(title="TUSKY AI", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.include_router(ai_routes.router)

    @app.get("/health")
    def liveness() -> dict[str, str]:
        return {"status": "ok"}

    @app.exception_handler(Exception)
    def unexpected(request: Request, err: Exception) -> JSONResponse:
        log.error("unhandled error on %s %s", request.method, request.url.path, exc_info=err)
        return JSONResponse({"detail": "Internal error"}, status_code=500)

    return app
