"""The gathered facts as a plain sheet. This, plus fenced news, is all the model may use."""

from __future__ import annotations

from datetime import timezone

from ..services.schemas import MatchEvidence, PlayedMatch, PlayerFigures, PlayerProfile, Record, TeamFacts, TeamProfile

RESULTS_SHOWN = 10
PLAYERS_SHOWN = 13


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


def _outcomes(evidence: MatchEvidence) -> list[tuple[str, float]]:
    """(side, probability); a draw the sport does not have is left out."""
    model = evidence.model
    outcomes = [("home", model.p_home), ("draw", model.p_draw), ("away", model.p_away)]
    return [(side, p) for side, p in outcomes if side != "draw" or p > 0]


def favourite(evidence: MatchEvidence) -> str | None:
    """"home", "draw" or "away": what the model rates highest."""
    return max(_outcomes(evidence), key=lambda o: o[1])[0] if evidence.model else None


def probability_statement(evidence: MatchEvidence) -> str | None:
    """The one place probabilities are put into words: by code, so they cannot be altered."""
    if not evidence.model:
        return None
    names = {"home": f"{evidence.match.home_team} to win", "draw": "a draw", "away": f"{evidence.match.away_team} to win"}
    parts = [f"{names[side]} {p * 100:.1f}%" for side, p in _outcomes(evidence)]
    return f"The model's probabilities: {', '.join(parts[:-1])} and {parts[-1]}."


def probability_lines(evidence: MatchEvidence, *, with_values: bool = True) -> list[str]:
    model, match = evidence.model, evidence.match
    if not model:
        return ["MODEL PROBABILITIES: none stored for this match"]
    names = {"home": f"{match.home_team} win", "draw": "draw", "away": f"{match.away_team} win"}
    lines = ["MODEL PROBABILITIES (from the prediction model; shown to readers beside your text, so do not write them):"]
    if with_values:
        lines += [f"  {names[side]}: {p * 100:.1f}%" for side, p in _outcomes(evidence)]
    lines.append(f"  Rated highest: {names[favourite(evidence)]}")
    if model.expected_home_score is not None and model.expected_away_score is not None:
        lines.append(f"  Expected score: {match.home_team} {model.expected_home_score:.1f}, {match.away_team} {model.expected_away_score:.1f}")
    return lines


def match_sheet(evidence: MatchEvidence, *, with_probabilities: bool = True) -> str:
    """Without probabilities it is what the written text is checked against."""
    m = evidence.match
    lines = [
        f"MATCH: {m.home_team} (listed first) v {m.away_team}",
        f"Sport: {m.sport}. Competition: {m.competition or 'not recorded'}. Format: {m.format or 'not applicable'}.",
        f"Starts: {m.kickoff.astimezone(timezone.utc):%Y-%m-%d %H:%M} UTC. Venue: {m.venue or 'not recorded'}.",
        *probability_lines(evidence, with_values=with_probabilities),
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
    return "\n".join([f"Sport: {profile.sport}", *_team("TEAM", profile.facts), *_gaps(profile.unavailable, [])])


def player_sheet(profile: PlayerProfile) -> str:
    lines = [f"PLAYER: {profile.name}", f"Sport: {profile.sport}. Figures cover the last {profile.window_months} months."]
    for name, figures in profile.by_format.items():
        lines += [f"Format {name}:", _player(figures)]
    return "\n".join(lines + _gaps(profile.unavailable, []))
