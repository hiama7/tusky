"""News search, for the website's backend only. The backend sends the published articles."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel, Field, model_validator

from ..core.security import require_service_token
from ..rag.documents import Article
from ..rag.search import NewsRetriever

router = APIRouter(prefix="/ai/news", dependencies=[Depends(require_service_token)])

TeamName = Annotated[str, Field(min_length=1, max_length=100)]


class SearchRequest(BaseModel):
    articles: list[Article] = Field(max_length=300)
    query: str = Field("", max_length=300)
    teams: list[TeamName] = Field(default_factory=list, max_length=4)
    category: str | None = Field(None, max_length=40)
    as_of: AwareDatetime | None = None  # for a match, its kick-off
    days: int = Field(14, ge=1, le=90)
    limit: int = Field(5, ge=1, le=20)

    @model_validator(mode="after")
    def something_to_look_for(self) -> "SearchRequest":
        if not self.query.strip() and not self.teams:
            raise ValueError("give a query or at least one team")
        return self


class Passage(BaseModel):
    article_id: int
    title: str
    text: str
    category: str
    publisher: str | None
    url: str | None
    published_at: datetime
    teams: list[str]


class SearchResult(BaseModel):
    passages: list[Passage]
    searched: int
    as_of: datetime


@router.post("/search", response_model=SearchResult)
def search(body: SearchRequest) -> SearchResult:
    now = datetime.now(timezone.utc)
    as_of = min(body.as_of or now, now)  # an article dated in the future is not yet published
    retriever = NewsRetriever(
        articles=body.articles, as_of=as_of, teams=body.teams, category=body.category,
        days=body.days, limit=body.limit,
    )
    return SearchResult(
        passages=[Passage(text=d.page_content, **d.metadata) for d in retriever.invoke(body.query)],
        searched=len(body.articles),
        as_of=as_of,
    )
