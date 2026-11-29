"""Gathers the facts an analysis may use. Nothing here is guessed: what is not stored is
listed under `unavailable`, so that a later step cannot fill the gap with invention.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

import psycopg

from ..database import queries as q
from .schemas import (
    CompetitionRecord, HeadToHead, MatchEvidence, MatchInfo, ModelOutput, PlayedMatch,
    PlayerFigures, PlayerProfile, Record, TeamFacts, TeamProfile, VenueHistory,
)

RECENT = 10
H2H_SHOWN = 10
PLAYER_MONTHS = 24

_NOT_COLLECTED = "not collected by any source"
UNAVAILABLE: dict[str, dict[str, str]] = {
    "football": {
        "injuries_and_availability": _NOT_COLLECTED,
        "line_ups": _NOT_COLLECTED,
        "player_statistics": "not stored for football",
        "venue_statistics": "venues are not recorded for football matches",
        "pitch_conditions": _NOT_COLLECTED,
        "weather": "not collected for football",
        "market_data": _NOT_COLLECTED,
    },
    "basketball": {
        "injuries_and_availability": _NOT_COLLECTED,
        "line_ups": _NOT_COLLECTED,
        "player_statistics": "not stored for basketball",
        "venue_statistics": "venues are not recorded for basketball matches",
        "market_data": _NOT_COLLECTED,
    },
    "cricket": {
        "injuries_and_availability": _NOT_COLLECTED,
        "confirmed_line_up": "only the players named for each team's previous match are known",
        "pitch_conditions": "no pitch reports are collected; past scores at a ground are not a pitch report",
        "weather": "the weather held is from a source whose free terms do not allow commercial use",
        "market_data": _NOT_COLLECTED,
    },
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _day(moment: datetime) -> str:
    return moment.date().isoformat()


def outcome(row: dict, team_id: int) -> str:
    """W, D, L or NR (no result) for one finished match, from `team_id`'s side."""
    if row["winner_team_id"] is not None:
        return "W" if row["winner_team_id"] == team_id else "L"
    if row["home_score"] is not None and row["away_score"] is not None and row["result_type"] in (None, "normal"):
        mine, theirs = (row["home_score"], row["away_score"]) if row["home_team_id"] == team_id else (row["away_score"], row["home_score"])
        return "W" if mine > theirs else "L" if mine < theirs else "D"
    return "D" if row["result_type"] in ("draw", "tie") else "NR"


def _played(row: dict, team_id: int) -> PlayedMatch:
    return PlayedMatch(
        match_id=row["id"], date=_day(row["start_time"]), competition=row["competition"], home=row["home_name"], away=row["away_name"],
        home_score=row["home_score"], away_score=row["away_score"], outcome=outcome(row, team_id),
    )


def record(rows: list[dict], team_id: int, *, with_scores: bool) -> Record:
    results = [outcome(r, team_id) for r in rows]
    scored = conceded = None
    if with_scores:
        pairs = [
            (r["home_score"], r["away_score"]) if r["home_team_id"] == team_id else (r["away_score"], r["home_score"])
            for r in rows if r["home_score"] is not None and r["away_score"] is not None
        ]
        scored, conceded = sum(p[0] for p in pairs), sum(p[1] for p in pairs)
    return Record(
        played=len(rows), won=results.count("W"), drawn=results.count("D"), lost=results.count("L"),
        no_result=results.count("NR"), scored=scored, conceded=conceded,
    )


def season_start(sport: str, kickoff: datetime) -> datetime:
    """Football and basketball seasons are counted from 1 July. Cricket records use the whole series."""
    if sport == "cricket":
        return datetime(1900, 1, 1, tzinfo=timezone.utc)
    year = kickoff.year if kickoff.month >= 7 else kickoff.year - 1
    return datetime(year, 7, 1, tzinfo=timezone.utc)


def _rate(numerator, denominator, scale: float = 1.0) -> float | None:
    return round(float(numerator) * scale / float(denominator), 2) if denominator else None


def player_figures(conn, players: list[dict], format: str, before: datetime) -> list[PlayerFigures]:
    if not players:
        return []
    ids = [p["id"] for p in players]
    since = before - timedelta(days=PLAYER_MONTHS * 30.44)
    bat = {r["player_id"]: r for r in q.batting(conn, ids, format, since, before)}
    bowl = {r["player_id"]: r for r in q.bowling(conn, ids, format, since, before)}
    out = []
    for p in players:
        b, w = bat.get(p["id"]), bowl.get(p["id"])
        out.append(PlayerFigures(
            player_id=p["id"], name=p["name"],
            batting_innings=b["innings"] if b else 0,
            runs=b["runs"] if b else 0,
            batting_average=_rate(b["runs"], b["dismissals"]) if b else None,
            strike_rate=_rate(b["runs"], b["balls"], 100) if b else None,
            best_score=b["best"] if b else None,
            bowling_innings=w["innings"] if w else 0,
            wickets=w["wickets"] if w else 0,
            economy=_rate(w["runs"], w["balls"], 6) if w else None,
        ))
    return out


def _team_facts(conn, sport: str, team_id: int, name: str, before: datetime, *, format: str | None = None,
                side: str | None = None, competition_id: int | None = None, competition: str | None = None,
                since: datetime | None = None) -> TeamFacts:
    with_scores = sport != "cricket"
    recent = q.team_results(conn, team_id, before, format=format, limit=RECENT)
    facts = TeamFacts(
        team_id=team_id, name=name,
        recent=[_played(r, team_id) for r in recent],
        recent_record=record(recent, team_id, with_scores=with_scores),
    )
    if side and with_scores:
        facts.side_record = record(q.team_results(conn, team_id, before, venue_side=side, limit=RECENT), team_id, with_scores=True)
    if competition_id is not None and since is not None:
        rows = q.competition_results(conn, team_id, competition_id, since, before)
        facts.competition_record = CompetitionRecord(
            competition=competition,
            since=_day(since) if since.year > 1900 else _day(rows[0]["start_time"] if rows else before),
            results_missing=q.results_missing(conn, team_id, competition_id, since, before),
            **record(rows, team_id, with_scores=with_scores).model_dump(),
        )
    if sport == "cricket" and format:
        named = q.last_lineup(conn, team_id, format, before)
        facts.players = player_figures(conn, named, format, before)
        facts.players_named_on = _day(named[0]["named_on"]) if named else None
    return facts


def _head_to_head(conn, home_id: int, away_id: int, before: datetime, format: str | None) -> HeadToHead:
    rows = q.head_to_head(conn, home_id, away_id, before, format=format)
    results = [outcome(r, home_id) for r in rows]
    return HeadToHead(
        meetings=len(rows), home_team_wins=results.count("W"), away_team_wins=results.count("L"),
        draws=results.count("D"), no_result=results.count("NR"), recent=[_played(r, home_id) for r in rows[:H2H_SHOWN]],
    )


def evidence_hash(evidence: dict) -> str:
    """Of the facts only: the time they were read does not count as a change."""
    stable = {k: v for k, v in evidence.items() if k not in ("data_as_of", "evidence_hash")}
    return hashlib.sha256(json.dumps(stable, sort_keys=True, default=str).encode()).hexdigest()


def match_evidence(conn: psycopg.Connection, match_id: int, now: datetime | None = None) -> MatchEvidence | None:
    m = q.match(conn, match_id)
    if not m:
        return None
    now = now or _utc_now()
    before = min(now, m["start_time"])  # never anything from the match itself or later
    sport, fmt = m["sport"], m["format"] if m["sport"] == "cricket" else None
    since = season_start(sport, m["start_time"])

    def facts(team_id: int, name: str, side: str) -> TeamFacts:
        return _team_facts(conn, sport, team_id, name, before, format=fmt, side=None if m["neutral_venue"] else side,
                           competition_id=m["competition_id"], competition=m["competition"], since=since)

    venue_name = m["venue_name"] or m["venue_text"]
    history = None
    if sport == "cricket" and m["venue_id"] and fmt:
        v = q.venue_history(conn, m["venue_id"], fmt, before)
        history = VenueHistory(
            name=venue_name or "Unknown ground", matches=v["matches"],
            average_first_innings=round(float(v["first_innings_runs"]), 1) if v["first_innings_runs"] is not None else None,
            chasing_win_share=_rate(v["chasing_wins"], v["decided"]),
        )

    p = q.stored_prediction(conn, match_id, m["start_time"])
    model = None if not p else ModelOutput(
        model_version=p["model_version"], p_home=p["p_home"], p_draw=p["p_draw"], p_away=p["p_away"],
        expected_home_score=p["exp_home_score"], expected_away_score=p["exp_away_score"],
        features=p["features"], factors=p["factors"], generated_at=p["updated_at"],
    )

    home = facts(m["home_team_id"], m["home_name"], "home")
    away = facts(m["away_team_id"], m["away_name"], "away")
    notes = []
    if not model:
        notes.append("No model prediction is stored for this match.")
    for team in (home, away):
        record_ = team.competition_record
        if record_ and record_.results_missing:
            notes.append(f"{record_.results_missing} of {team.name}'s fixtures in this competition have no stored result.")

    evidence = MatchEvidence(
        match=MatchInfo(
            match_id=m["id"], sport=sport, competition=m["competition"], season=m["competition_season"], format=m["format"],
            kickoff=m["start_time"], status=m["status"], home_team=m["home_name"], away_team=m["away_name"], venue=venue_name,
        ),
        home=home, away=away,
        head_to_head=_head_to_head(conn, m["home_team_id"], m["away_team_id"], before, fmt),
        venue_history=history, model=model,
        unavailable=UNAVAILABLE.get(sport, {}), notes=notes, data_as_of=before, evidence_hash="",
    )
    evidence.evidence_hash = evidence_hash(evidence.model_dump(mode="json"))
    return evidence


def team_profile(conn: psycopg.Connection, team_id: int, format: str | None = None, now: datetime | None = None) -> TeamProfile | None:
    t = q.team(conn, team_id)
    if not t:
        return None
    now = now or _utc_now()
    sport = t["sport"]
    facts = _team_facts(conn, sport, t["id"], t["name"], now, format=format if sport == "cricket" else None)
    return TeamProfile(sport=sport, facts=facts, unavailable=UNAVAILABLE.get(sport, {}), data_as_of=now)


def player_profile(conn: psycopg.Connection, player_id: int, now: datetime | None = None) -> PlayerProfile | None:
    p = q.player(conn, player_id)
    if not p:
        return None
    now = now or _utc_now()
    by_format = {}
    if p["sport"] == "cricket":
        since = now - timedelta(days=PLAYER_MONTHS * 30.44)
        for fmt in q.player_formats(conn, player_id, since, now):
            by_format[fmt] = player_figures(conn, [p], fmt, now)[0]
    return PlayerProfile(
        player_id=p["id"], name=p["name"], sport=p["sport"], window_months=PLAYER_MONTHS,
        by_format=by_format, unavailable=UNAVAILABLE.get(p["sport"], {}), data_as_of=now,
    )
