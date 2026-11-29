"""The shape of the facts gathered about a match, team or player."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

Outcome = Literal["W", "D", "L", "NR"]


class PlayedMatch(BaseModel):
    match_id: int
    date: str
    competition: str | None
    home: str
    away: str
    home_score: int | None
    away_score: int | None
    outcome: Outcome  # for the team this list belongs to


class Record(BaseModel):
    played: int
    won: int
    drawn: int
    lost: int
    no_result: int
    scored: int | None  # goals or points; not kept for cricket
    conceded: int | None


class CompetitionRecord(Record):
    competition: str | None
    since: str
    # matches that should have a result but do not: the record may be incomplete by this many
    results_missing: int


class PlayerFigures(BaseModel):
    player_id: int
    name: str
    batting_innings: int = 0
    runs: int = 0
    batting_average: float | None = None
    strike_rate: float | None = None
    best_score: int | None = None
    bowling_innings: int = 0
    wickets: int = 0
    economy: float | None = None


class TeamFacts(BaseModel):
    team_id: int
    name: str
    recent: list[PlayedMatch]
    recent_record: Record
    # football and basketball: the home side's home games, the away side's away games
    side_record: Record | None = None
    competition_record: CompetitionRecord | None = None
    players: list[PlayerFigures] = []
    players_named_on: str | None = None  # the match those players were last named for


class HeadToHead(BaseModel):
    meetings: int
    home_team_wins: int  # wins of the team playing at home in the match being studied
    away_team_wins: int
    draws: int
    no_result: int
    recent: list[PlayedMatch]  # outcomes are for the home team of the studied match


class VenueHistory(BaseModel):
    name: str
    matches: int
    average_first_innings: float | None
    chasing_win_share: float | None


class ModelOutput(BaseModel):
    """Copied from the ML service. This service never calculates or changes these."""

    model_version: str
    p_home: float
    p_draw: float
    p_away: float
    expected_home_score: float | None
    expected_away_score: float | None
    features: dict | None
    # football GLM only: each input group's effect on expected goals; positive favours home
    factors: dict[str, float] | None = None
    generated_at: datetime


class MatchInfo(BaseModel):
    match_id: int
    sport: str
    competition: str | None
    season: str | None
    format: str | None
    kickoff: datetime
    status: str
    home_team: str
    away_team: str
    venue: str | None


class MatchEvidence(BaseModel):
    match: MatchInfo
    home: TeamFacts
    away: TeamFacts
    head_to_head: HeadToHead
    venue_history: VenueHistory | None = None
    model: ModelOutput | None
    unavailable: dict[str, str]  # what was asked for but is not known, and why
    notes: list[str]
    data_as_of: datetime
    evidence_hash: str  # changes when the facts change


class TeamProfile(BaseModel):
    sport: str
    facts: TeamFacts
    unavailable: dict[str, str]
    data_as_of: datetime


class PlayerProfile(BaseModel):
    player_id: int
    name: str
    sport: str
    window_months: int
    by_format: dict[str, PlayerFigures]
    unavailable: dict[str, str]
    data_as_of: datetime
