"""The gathered facts as a plain sheet. This, plus fenced news, is all the model may use."""

from __future__ import annotations

import unicodedata
from datetime import timezone
from typing import TypeVar

from pydantic import BaseModel

from ..services.schemas import MatchEvidence, PlayedMatch, PlayerFigures, PlayerProfile, Record, TeamFacts, TeamProfile
from .probabilities import Shown

RESULTS_SHOWN = 10
PLAYERS_SHOWN = 13
NAME_LIMIT = 160

Facts = TypeVar("Facts", bound=BaseModel)


def _one_line(value):
    """Names come from outside sources: no line breaks, hidden characters or tags, and not long."""
    if isinstance(value, str):
        kept = "".join(" " if unicodedata.category(c).startswith("C") else c for c in value)
        return " ".join(kept.replace("<", " ").replace(">", " ").split())[:NAME_LIMIT]
    if isinstance(value, dict):
        return {k: _one_line(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_one_line(v) for v in value]
    return value


def _safe(facts: Facts) -> Facts:
    """A cleaned copy for the prompt; the original is left alone."""
    return type(facts).model_validate(_one_line(facts.model_dump()))


def _score(m: PlayedMatch) -> str:
    middle = f"{m.home_score}-{m.away_score}" if m.home_score is not None and m.away_score is not None else "v"
    word = {"W": "won", "D": "drawn", "L": "lost", "NR": "no result"}[m.outcome]
    return f"  {m.date}: {m.home} {middle} {m.away} ({word})"


def _record(r: Record) -> str:
    text = f"played {r.played}, won {r.won}, drawn {r.drawn}, lost {r.lost}"
    if r.no_result:
        text += f", no result {r.no_result}"
    if r.scored is not None:
        text += f", scored {r.scored}, conceded {r.conceded}"
    return text


def _player(p: PlayerFigures) -> str:
    parts = []
    if p.batting_innings:
        batting = f"batting: {p.batting_innings} innings, {p.runs} runs"
        if p.batting_average is not None:
            batting += f", average {p.batting_average}"
        if p.strike_rate is not None:
            batting += f", strike rate {p.strike_rate}"
        if p.best_score is not None:
            batting += f", best {p.best_score}"
        parts.append(batting)
    if p.bowling_innings:
        bowling = f"bowling: {p.bowling_innings} innings, {p.wickets} wickets"
        if p.economy is not None:
            bowling += f", economy {p.economy}"
        parts.append(bowling)
    return f"  {p.name} - {'; '.join(parts) or 'no figures in this period'}"


def _team(label: str, team: TeamFacts, side: str | None = None) -> list[str]:
    lines = [f"{label}: {team.name}", f"Last {team.recent_record.played} matches (results from {team.name}'s side): {_record(team.recent_record)}"]
    lines += [_score(m) for m in team.recent[:RESULTS_SHOWN]]
    if team.side_record and side:
        lines.append(f"Recent {side} matches: {_record(team.side_record)}")
    if season := team.competition_record:
        lines.append(f"In {season.competition} since {season.since}: {_record(season)}")
        if season.results_missing:
            lines.append(f"  {season.results_missing} fixtures have no stored result, so this record is incomplete")
    if team.players:
        lines.append(f"Players named for the match on {team.players_named_on} (not a confirmed selection), figures over 24 months:")
        # the busiest first, so a long squad list does not drown the useful ones
        busiest = sorted(team.players, key=lambda p: p.batting_innings + p.bowling_innings, reverse=True)
        lines += [_player(p) for p in busiest[:PLAYERS_SHOWN]]
    return lines


def _gaps(unavailable: dict[str, str], notes: list[str]) -> list[str]:
    lines = []
    if unavailable:
        lines.append("NOT AVAILABLE (say nothing about these beyond that they are unknown):")
        lines += [f"  {name.replace('_', ' ')}: {why}" for name, why in unavailable.items()]
    lines += [f"Note: {note}" for note in notes]
    return lines


def probability_lines(evidence: MatchEvidence, shown: Shown | None, *, with_values: bool = True) -> list[str]:
    model, match = evidence.model, evidence.match
    if not shown:
        return ["PROBABILITIES: none for this match"]
    names = {"home": f"{match.home_team} win", "draw": "draw", "away": f"{match.away_team} win"}
    title = "MODEL PROBABILITIES" if shown.basis == "model" else "PUBLISHED PROBABILITIES"
    lines = [f"{title} (shown to readers beside your text, so do not write them):"]
    if with_values:
        lines += [f"  {names[side]}: {value:.1f}%" for side, value in shown.values]
    lines.append(f"  Rated highest: {names[shown.favourite]}")
    if shown.basis == "model":
        if model.expected_home_score is not None and model.expected_away_score is not None:
            lines.append(f"  Expected score: {match.home_team} {model.expected_home_score:.1f}, {match.away_team} {model.expected_away_score:.1f}")
        if shown.factors:
            lines.append("WHAT PUSHES THE MODEL'S EXPECTED GOALS (these, and only these, are known to move it):")
            lines += [
                f"  {f.factor}: {f.strength}" + (f", towards {f.favours}" if f.favours else "")
                for f in shown.factors
            ]
    return lines


def match_sheet(evidence: MatchEvidence, shown: Shown | None, *, with_probabilities: bool = True) -> str:
    """Without probabilities it is what the written text is checked against."""
    evidence = _safe(evidence)
    if shown:
        shown = shown.model_copy(update={"factors": [type(f).model_validate(_one_line(f.model_dump())) for f in shown.factors]})
    m = evidence.match
    lines = [
        f"MATCH: {m.home_team} (listed first) v {m.away_team}",
        f"Sport: {m.sport}. Competition: {m.competition or 'not recorded'}. Format: {m.format or 'not applicable'}.",
        f"Starts: {m.kickoff.astimezone(timezone.utc):%Y-%m-%d %H:%M} UTC. Venue: {m.venue or 'not recorded'}.",
        *probability_lines(evidence, shown, with_values=with_probabilities),
        *_team("HOME SIDE", evidence.home, "home"),
        *_team("AWAY SIDE", evidence.away, "away"),
    ]
    h = evidence.head_to_head
    lines.append(
        f"HEAD TO HEAD (stored meetings): {h.meetings} meetings, {m.home_team} won {h.home_team_wins}, "
        f"{m.away_team} won {h.away_team_wins}, drawn {h.draws}, no result {h.no_result}"
    )
    lines += [_score(x).replace("(", f"({m.home_team}: ") for x in h.recent]
    if v := evidence.venue_history:
        venue = f"GROUND: {v.name}: {v.matches} earlier matches in this format"
        if v.average_first_innings is not None:
            venue += f", average first innings {v.average_first_innings}"
        if v.chasing_win_share is not None:
            venue += f", chasing side won {v.chasing_win_share * 100:.0f}% of decided matches"
        lines.append(venue)
    return "\n".join(lines + _gaps(evidence.unavailable, evidence.notes))


def team_sheet(profile: TeamProfile) -> str:
    profile = _safe(profile)
    return "\n".join([f"Sport: {profile.sport}", *_team("TEAM", profile.facts), *_gaps(profile.unavailable, [])])


def player_sheet(profile: PlayerProfile) -> str:
    profile = _safe(profile)
    lines = [f"PLAYER: {profile.name}", f"Sport: {profile.sport}. Figures cover the last {profile.window_months} months."]
    for name, figures in profile.by_format.items():
        lines += [f"Format {name}:", _player(figures)]
    return "\n".join(lines + _gaps(profile.unavailable, []))
