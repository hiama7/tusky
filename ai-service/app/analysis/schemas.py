"""What the language model is asked to write, and what the service returns.

The model's schemas hold words only. No field can carry a probability: those are copied
from the stored prediction into the response by code. The schemas avoid defaults and
length limits because strict structured output rejects them; `checks.py` enforces limits.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ..services.schemas import ModelOutput
from .probabilities import Factor, Published


class _Written(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KeyPlayer(_Written):
    name: str
    reason: str


class Side(_Written):
    strengths: list[str]
    weaknesses: list[str]


class MatchText(_Written):
    overview: str
    team_comparison: str
    home: Side
    away: Side
    key_players: list[KeyPlayer]
    historical: str
    key_factors: list[str]
    model_explanation: str | None  # null when there is no stored prediction
    risk_factors: list[str]
    summary: str


class TeamText(_Written):
    overview: str
    recent_form: str
    strengths: list[str]
    weaknesses: list[str]
    key_players: list[KeyPlayer]
    summary: str


class PlayerText(_Written):
    overview: str
    batting: str | None
    bowling: str | None
    summary: str


class NewsText(_Written):
    sport: Literal["football", "cricket", "basketball", "tennis", "other", "unclear"]
    teams: list[str]
    players: list[str]
    tournament: str | None
    summary: str
    possible_implications: list[str]
    importance: Literal["low", "medium", "high"]


class Usage(BaseModel):
    provider: str
    model: str | None
    attempts: int
    input_tokens: int | None
    output_tokens: int | None


class NewsRef(BaseModel):
    ref: str  # n1, n2 ... as the model saw it
    article_id: int
    title: str
    publisher: str | None
    url: str | None
    published_at: datetime


class Result(BaseModel):
    # ok: passed the checks. rejected: failed them, so no text is returned.
    # insufficient_data: too little stored to write about; no model was called.
    # dry_run: AI_PROVIDER=fake; the text is a stand-in.
    status: Literal["ok", "rejected", "insufficient_data", "dry_run"]
    problems: list[str] = []
    usage: Usage | None = None
    unavailable: dict[str, str] = {}
    notes: list[str] = []
    news_used: list[NewsRef] = []
    data_as_of: datetime
    generated_at: datetime
    prompt_version: str
    input_hash: str  # unchanged inputs give the same value: no need to generate again


class MatchAnalysis(Result):
    match_id: int
    model_output: ModelOutput | None  # copied from the ML service, never written by the model
    published: Published | None = None  # the website's numbers, as the caller sent them
    probability_basis: Literal["model", "published"] | None = None
    probability_statement: str | None = None  # written by code
    model_factors: list[Factor] = []
    analysis: MatchText | None = None


class TeamAnalysis(Result):
    team_id: int
    analysis: TeamText | None = None


class PlayerAnalysis(Result):
    player_id: int
    analysis: PlayerText | None = None


class LinkedMatch(BaseModel):
    match_id: int
    teams_named: list[str]


class NewsAnalysis(Result):
    article_id: int
    publisher: str | None
    url: str | None
    published_at: datetime
    linked_matches: list[LinkedMatch] = []  # found by team name, not by the model
    analysis: NewsText | None = None
