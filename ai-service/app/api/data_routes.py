"""The facts behind an analysis, for the website's backend only.

These include the model's probabilities, which are paid content: the backend must check
the viewer's purchase before passing anything on.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Literal, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from ..core.security import require_service_token
from ..database.connection import DatabaseUnavailable
from ..services import evidence
from ..services.schemas import MatchEvidence, PlayerProfile, TeamProfile

router = APIRouter(prefix="/ai/data", dependencies=[Depends(require_service_token)])

MAX_ID = 2**31 - 1
# Annotated, not a shared Path() default: FastAPI renames a shared one after its first user
Id = Annotated[int, Path(ge=1, le=MAX_ID)]
T = TypeVar("T")


def _read(request: Request, build: Callable[..., T | None], *args) -> T:
    try:
        with request.app.state.database.connection() as conn:
            found = build(conn, *args)
    except DatabaseUnavailable as err:
        raise HTTPException(503, str(err)) from err
    if found is None:
        raise HTTPException(404, "Not found")
    return found


@router.get("/matches/{match_id}", response_model=MatchEvidence)
def match(request: Request, match_id: Id) -> MatchEvidence:
    return _read(request, evidence.match_evidence, match_id)


@router.get("/teams/{team_id}", response_model=TeamProfile)
def team(request: Request, team_id: Id, format: Literal["T20", "ODI", "Test"] | None = Query(None)) -> TeamProfile:
    return _read(request, evidence.team_profile, team_id, format)


@router.get("/players/{player_id}", response_model=PlayerProfile)
def player(request: Request, player_id: Id) -> PlayerProfile:
    return _read(request, evidence.player_profile, player_id)
