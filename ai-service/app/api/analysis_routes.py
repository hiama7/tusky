"""Generating, storing and approving analyses, for the website's backend only.

Each generation may cost money, and the results hold paid content: the backend decides
who may ask (an admin, never a visitor) and checks a viewer's purchase before showing
anything. A result is reused while its inputs are unchanged, and there is a daily limit.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..ai.llm import LLMNotConfigured
from ..ai.writer import LLMFailed, Writer, build_writer, dry_run
from ..analysis import service
from ..analysis.probabilities import Published
from ..analysis.schemas import Result
from ..core.security import require_service_token
from ..database import store
from ..database.connection import DatabaseUnavailable
from ..rag.documents import Article
from ..services import evidence
from .data_routes import Id, _read

router = APIRouter(prefix="/ai", dependencies=[Depends(require_service_token)])

Kind = Literal["match", "team", "player", "news"]
# one generation at a time per subject, so two clicks do not pay twice
_locks: defaultdict[tuple[str, int], threading.Lock] = defaultdict(threading.Lock)


class MatchRequest(BaseModel):
    articles: list[Article] = Field(default_factory=list, max_length=300)
    published: Published | None = None  # the website's probabilities, if it has published any


class NewsRequest(BaseModel):
    article: Article
    matches: list[service.CandidateMatch] = Field(default_factory=list, max_length=200)


class Approval(BaseModel):
    approved_by: str = Field(min_length=1, max_length=200)


class Stored(BaseModel):
    id: int | None  # None: nothing was stored (too little data to write about)
    cached: bool = False
    approved_at: datetime | None = None
    approved_by: str | None = None
    result: dict


class StoredPair(BaseModel):
    latest: Stored | None
    approved: Stored | None


def _stored(row: dict, *, cached: bool = False) -> Stored:
    return Stored(id=row["id"], cached=cached, approved_at=row["approved_at"], approved_by=row["approved_by"], result=row["body"])


def _writer(request: Request) -> Writer:
    # tests put their own writer on the app; otherwise it follows the settings
    if writer := getattr(request.app.state, "writer", None):
        return writer
    try:
        return build_writer(request.app.state.settings)
    except LLMNotConfigured as err:
        raise HTTPException(503, f"The model is not configured: {err}") from err


def _db(request: Request, work: Callable):
    """Runs `work(conn)` in one transaction on the writing connection."""
    try:
        with request.app.state.store.connection() as conn:
            return work(conn)
    except DatabaseUnavailable as err:
        raise HTTPException(503, str(err)) from err


def _generate(
    request: Request, kind: Kind, subject_id: int, build: Callable[[Writer], Result], *, force: bool,
) -> Stored:
    settings = request.app.state.settings
    writer = _writer(request)
    started = time.monotonic()

    def took() -> int:
        return int((time.monotonic() - started) * 1000)

    with _locks[(kind, subject_id)]:
        # a dry run costs nothing and gives the hash of the inputs the real run would use
        preview = build(dry_run)
        if preview.status == "insufficient_data":
            _db(request, lambda c: store.log(c, kind, subject_id, "insufficient_data", took()))
            return Stored(id=None, result=preview.model_dump(mode="json"))

        reusable = ["ok", "dry_run"] if writer is dry_run else ["ok"]
        if not force:
            if row := _db(request, lambda c: store.find(c, kind, subject_id, preview.input_hash, reusable)):
                _db(request, lambda c: store.log(c, kind, subject_id, "cached", took()))
                return _stored(row, cached=True)

        midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        if writer is not dry_run and _db(request, lambda c: store.generated_since(c, midnight)) >= settings.daily_limit:
            raise HTTPException(429, f"Today's limit of {settings.daily_limit} generations is reached")

        try:
            result = build(writer)
        except LLMFailed as err:
            failure = str(err)
            spent = {"provider": settings.provider, "model": settings.model,
                     "input_tokens": err.input_tokens, "output_tokens": err.output_tokens}
            _db(request, lambda c: store.log(c, kind, subject_id, "error", took(), error=failure, usage=spent))
            raise HTTPException(502, failure) from err

        data = result.model_dump(mode="json")
        model_output = data.get("model_output") or {}

        def keep(c):
            row = store.save(c, kind, subject_id, data, model_output.get("model_version"))
            store.log(c, kind, subject_id, result.status, took(), usage=data.get("usage"))
            return row

        return _stored(_db(request, keep))


Force = Query(False, description="write again even if the inputs have not changed")


@router.post("/analyze/match/{match_id}", response_model=Stored)
def match(request: Request, match_id: Id, body: MatchRequest | None = None, force: bool = Force) -> Stored:
    facts = _read(request, evidence.match_evidence, match_id)
    body = body or MatchRequest()
    settings = request.app.state.settings
    return _generate(request, "match", match_id, force=force,
                     build=lambda writer: service.analyse_match(settings, writer, facts, body.articles, body.published))


@router.post("/analyze/team/{team_id}", response_model=Stored)
def team(request: Request, team_id: Id, format: Literal["T20", "ODI", "Test"] | None = Query(None), force: bool = Force) -> Stored:
    profile = _read(request, evidence.team_profile, team_id, format)
    settings = request.app.state.settings
    return _generate(request, "team", team_id, force=force,
                     build=lambda writer: service.analyse_team(settings, writer, team_id, profile))


@router.post("/analyze/player/{player_id}", response_model=Stored)
def player(request: Request, player_id: Id, force: bool = Force) -> Stored:
    profile = _read(request, evidence.player_profile, player_id)
    settings = request.app.state.settings
    return _generate(request, "player", player_id, force=force,
                     build=lambda writer: service.analyse_player(settings, writer, profile))


@router.post("/analyze/news", response_model=Stored)
def news(request: Request, body: NewsRequest, force: bool = Force) -> Stored:
    settings = request.app.state.settings
    return _generate(request, "news", body.article.id, force=force,
                     build=lambda writer: service.analyse_news(settings, writer, body.article, body.matches))


@router.get("/analyses/{kind}/{subject_id}", response_model=StoredPair)
def read(request: Request, kind: Kind, subject_id: Id) -> StoredPair:
    def both(c):
        return store.latest(c, kind, subject_id), store.approved(c, kind, subject_id)

    newest, live = _db(request, both)
    return StoredPair(latest=_stored(newest) if newest else None, approved=_stored(live) if live else None)


@router.post("/analyses/{analysis_id}/approve", response_model=Stored)
def approve(request: Request, analysis_id: Id, body: Approval) -> Stored:
    row = _db(request, lambda c: store.approve(c, analysis_id, body.approved_by))
    if not row:
        raise HTTPException(409, "Only an analysis that passed the checks can be approved")
    return _stored(row)


@router.post("/analyses/{kind}/{subject_id}/withdraw")
def withdraw(request: Request, kind: Kind, subject_id: Id) -> dict[str, int]:
    return {"withdrawn": _db(request, lambda c: store.withdraw(c, kind, subject_id))}


@router.get("/usage")
def usage(request: Request, days: int = Query(30, ge=1, le=365)) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    summary = _db(request, lambda c: store.usage_summary(c, since))
    return {**summary, "daily_limit": request.app.state.settings.daily_limit}
