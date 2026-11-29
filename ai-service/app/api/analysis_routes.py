"""Generating analyses, for the website's backend only.

Each call may cost money, and the results hold paid content: the backend decides who may
ask (an admin or a schedule, not a visitor), stores the result, and checks a viewer's
purchase before showing it. Nothing is stored here.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..ai.llm import LLMNotConfigured
from ..ai.writer import LLMFailed, Writer, build_writer
from ..analysis import service
from ..analysis.probabilities import Published
from ..analysis.schemas import MatchAnalysis, NewsAnalysis, PlayerAnalysis, TeamAnalysis
from ..core.security import require_service_token
from ..rag.documents import Article
from ..services import evidence
from .data_routes import Id, _read

router = APIRouter(prefix="/ai/analyze", dependencies=[Depends(require_service_token)])

T = TypeVar("T")


class MatchRequest(BaseModel):
    articles: list[Article] = Field(default_factory=list, max_length=300)
    published: Published | None = None  # the website's probabilities, if it has published any


class NewsRequest(BaseModel):
    article: Article
    matches: list[service.CandidateMatch] = Field(default_factory=list, max_length=200)


def _writer(request: Request) -> Writer:
    # tests put their own writer on the app; otherwise it follows the settings
    if writer := getattr(request.app.state, "writer", None):
        return writer
    try:
        return build_writer(request.app.state.settings)
    except LLMNotConfigured as err:
        raise HTTPException(503, f"The model is not configured: {err}") from err


def _generate(build: Callable[[], T]) -> T:
    try:
        return build()
    except LLMFailed as err:
        raise HTTPException(502, str(err)) from err


@router.post("/match/{match_id}", response_model=MatchAnalysis)
def match(request: Request, match_id: Id, body: MatchRequest | None = None) -> MatchAnalysis:
    writer = _writer(request)
    facts = _read(request, evidence.match_evidence, match_id)
    body = body or MatchRequest()
    return _generate(lambda: service.analyse_match(request.app.state.settings, writer, facts, body.articles, body.published))


@router.post("/team/{team_id}", response_model=TeamAnalysis)
def team(request: Request, team_id: Id, format: Literal["T20", "ODI", "Test"] | None = Query(None)) -> TeamAnalysis:
    writer = _writer(request)
    profile = _read(request, evidence.team_profile, team_id, format)
    return _generate(lambda: service.analyse_team(request.app.state.settings, writer, team_id, profile))


@router.post("/player/{player_id}", response_model=PlayerAnalysis)
def player(request: Request, player_id: Id) -> PlayerAnalysis:
    writer = _writer(request)
    profile = _read(request, evidence.player_profile, player_id)
    return _generate(lambda: service.analyse_player(request.app.state.settings, writer, profile))


@router.post("/news", response_model=NewsAnalysis)
def news(request: Request, body: NewsRequest) -> NewsAnalysis:
    writer = _writer(request)
    return _generate(lambda: service.analyse_news(request.app.state.settings, writer, body.article, body.matches))
