"""Routes under /ai. Every one needs the service token."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from ..ai.llm import LLMNotConfigured, build_chat_model
from ..core.security import require_service_token

router = APIRouter(prefix="/ai", dependencies=[Depends(require_service_token)])


class LLMStatus(BaseModel):
    provider: str
    model: str | None
    # settings are complete; this does not prove that the key or model name works
    configured: bool
    problem: str | None = None


class DatabaseStatus(BaseModel):
    configured: bool
    reachable: bool


class AIHealth(BaseModel):
    status: str
    llm: LLMStatus
    database: DatabaseStatus


@router.get("/health", response_model=AIHealth)
def ai_health(request: Request) -> AIHealth:
    settings = request.app.state.settings
    problem = None
    try:
        build_chat_model(settings)
    except LLMNotConfigured as err:
        problem = str(err)
    database = request.app.state.database
    reachable = database.configured and database.reachable()
    return AIHealth(
        status="ok" if not problem and reachable else "degraded",
        database=DatabaseStatus(configured=database.configured, reachable=reachable),
        llm=LLMStatus(provider=settings.provider, model=settings.model, configured=problem is None, problem=problem),
    )
