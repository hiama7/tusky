"""The four analyses. Each takes facts already read, so no database connection is held
while the model writes.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from pydantic import BaseModel

from ..ai.writer import Writer, dry_run
from ..core.config import Settings
from ..rag.context import format_context
from ..rag.documents import Article, to_documents
from ..rag.search import NewsRetriever, mentioned
from ..services.schemas import MatchEvidence, PlayerProfile, TeamProfile
from . import graph, prompts
from .checks import check_favourite, check_players, check_text, named_in
from .facts import match_sheet, player_sheet, team_sheet
from .probabilities import Published, shown_probabilities
from .schemas import (
    LinkedMatch, MatchAnalysis, MatchText, NewsAnalysis, NewsRef, NewsText, PlayerAnalysis, PlayerText,
    TeamAnalysis, TeamText, Usage,
)


class CandidateMatch(BaseModel):
    match_id: int
    home: str
    away: str
    category: str = ""  # the news category of its sport, such as "Cricket"


def _hash(*parts) -> str:
    return hashlib.sha256(json.dumps([prompts.PROMPT_VERSION, *parts], sort_keys=True, default=str).encode()).hexdigest()


def _common(**extra) -> dict:
    return {"generated_at": datetime.now(timezone.utc), "prompt_version": prompts.PROMPT_VERSION, **extra}


def _written(settings: Settings, writer: Writer, schema, instructions: str, material: str, check) -> dict:
    outcome = graph.run(writer, schema, f"{prompts.COMMON}\n\n{instructions}", material, check)
    dry = writer is dry_run
    return {
        "analysis": outcome["answer"],
        "status": "rejected" if outcome["answer"] is None else "dry_run" if dry else "ok",
        "problems": outcome["problems"],
        "usage": Usage(
            provider=settings.provider, model=settings.model, attempts=outcome["attempts"],
            input_tokens=outcome["input_tokens"], output_tokens=outcome["output_tokens"],
        ),
    }


def analyse_match(
    settings: Settings, writer: Writer, evidence: MatchEvidence, articles: list[Article], published: Published | None = None,
) -> MatchAnalysis:
    match = evidence.match
    shown = shown_probabilities(evidence, published)
    documents = NewsRetriever(
        articles=articles, as_of=evidence.data_as_of, teams=[match.home_team, match.away_team], category=match.sport,
    ).invoke("")
    news = format_context(documents)
    used = [
        NewsRef(ref=f"n{i}", **{k: d.metadata[k] for k in ("article_id", "title", "publisher", "url", "published_at")})
        for i, d in enumerate(documents, 1)
    ]
    notes = list(evidence.notes)
    if shown and shown.basis == "published":
        notes.append("The published probabilities are not the stored model's output, so no model factors are given.")
    common = _common(
        match_id=match.match_id, model_output=evidence.model, unavailable=evidence.unavailable, notes=notes,
        published=published, probability_basis=shown.basis if shown else None,
        probability_statement=shown.statement if shown else None, model_factors=shown.factors if shown else [],
        news_used=used, data_as_of=evidence.data_as_of,
        input_hash=_hash(
            "match", evidence.evidence_hash, [(d.metadata["article_id"], d.page_content) for d in documents],
            published.model_dump() if published else None,
        ),
    )
    if not shown and not evidence.home.recent and not evidence.away.recent:
        return MatchAnalysis(status="insufficient_data", problems=["No results and no prediction are stored."], **common)

    sheet = match_sheet(evidence, shown)
    players = [p.name for team in (evidence.home, evidence.away) for p in team.players]

    checked_against = match_sheet(evidence, shown, with_probabilities=False)
    top = shown.favourite if shown else None
    explainable = bool(shown) and shown.basis == "model"

    def check(text: MatchText) -> list[str]:
        problems = check_text(
            text, f"{checked_against}\n{news}", evidence.unavailable, news, percent_sources=checked_against,
        )
        if top in ("home", "away"):
            best, other = (match.home_team, match.away_team) if top == "home" else (match.away_team, match.home_team)
            problems += check_favourite(text, best, [other])
        problems += check_players([p.name for p in text.key_players], players)
        if writer is not dry_run and explainable != bool(text.model_explanation):
            problems.append("model_explanation must be written when MODEL PROBABILITIES are given, and null otherwise.")
        return problems

    material = f"FACTS\n{sheet}\n\nNEWS\n{news or 'No news items.'}"
    return MatchAnalysis(**_written(settings, writer, MatchText, prompts.MATCH, material, check), **common)


def analyse_team(settings: Settings, writer: Writer, team_id: int, profile: TeamProfile) -> TeamAnalysis:
    sheet = team_sheet(profile)
    common = _common(
        team_id=team_id, unavailable=profile.unavailable, data_as_of=profile.data_as_of,
        input_hash=_hash("team", profile.facts.model_dump(mode="json")),
    )
    if not profile.facts.recent:
        return TeamAnalysis(status="insufficient_data", problems=["No finished matches are stored for this team."], **common)

    def check(text: TeamText) -> list[str]:
        return check_text(text, sheet, profile.unavailable) + check_players(
            [p.name for p in text.key_players], [p.name for p in profile.facts.players])

    return TeamAnalysis(**_written(settings, writer, TeamText, prompts.TEAM, f"FACTS\n{sheet}", check), **common)


def analyse_player(settings: Settings, writer: Writer, profile: PlayerProfile) -> PlayerAnalysis:
    sheet = player_sheet(profile)
    common = _common(
        player_id=profile.player_id, unavailable=profile.unavailable, data_as_of=profile.data_as_of,
        input_hash=_hash("player", profile.name, {k: v.model_dump() for k, v in profile.by_format.items()}),
    )
    if not any(f.batting_innings or f.bowling_innings for f in profile.by_format.values()):
        return PlayerAnalysis(status="insufficient_data", problems=["No figures are stored for this player."], **common)

    def check(text: PlayerText) -> list[str]:
        return check_text(text, sheet, profile.unavailable)

    return PlayerAnalysis(**_written(settings, writer, PlayerText, prompts.PLAYER, f"FACTS\n{sheet}", check), **common)


def link_matches(article: Article, matches: list[CandidateMatch]) -> list[LinkedMatch]:
    text = f"{article.title} . {article.summary} . {article.body}"
    linked = []
    for match in matches:
        if match.category and article.category and match.category.lower() != article.category.lower():
            continue
        named = mentioned(text, [match.home, match.away])
        if named:
            linked.append(LinkedMatch(match_id=match.match_id, teams_named=named))
    # matches with both sides named first
    return sorted(linked, key=lambda m: len(m.teams_named), reverse=True)


def analyse_news(settings: Settings, writer: Writer, article: Article, matches: list[CandidateMatch]) -> NewsAnalysis:
    documents = to_documents(article)
    # the whole item, not one passage; the fence is the same as for retrieved news
    documents[0].page_content = "\n".join(d.page_content for d in documents)
    news = format_context(documents[:1])
    now = datetime.now(timezone.utc)
    common = _common(
        article_id=article.id, publisher=article.publisher, url=article.url, published_at=article.published_at,
        linked_matches=link_matches(article, matches), data_as_of=now,
        input_hash=_hash("news", news),
    )
    item = f"{documents[0].metadata['title']}\n{documents[0].page_content}"

    def check(text: NewsText) -> list[str]:
        problems = check_text(text, news, {})
        names = [*text.teams, *text.players, *([text.tournament] if text.tournament else [])]
        if missing := [n for n in names if not named_in(n, item)]:
            problems.append(f"These names do not appear in the item: {', '.join(missing)}.")
        return problems

    return NewsAnalysis(**_written(settings, writer, NewsText, prompts.NEWS, f"NEWS\n{news}", check), **common)
