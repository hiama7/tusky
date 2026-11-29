"""Every SQL statement the service runs. Values are always passed as parameters.

"Before" is the cut-off: only matches that had started before it are read, so facts
about a match never include that match or anything after it.
"""

from __future__ import annotations

from datetime import datetime

import psycopg

MATCH = """
select m.id, m.start_time, m.status::text as status, m.format, m.venue_id, m.venue as venue_text,
       m.home_team_id, m.away_team_id, m.competition_id, m.neutral_venue,
       s.code as sport, c.name as competition, c.season as competition_season,
       h.name as home_name, a.name as away_name, v.name as venue_name, v.city as venue_city
  from matches m
  join sports s on s.id = m.sport_id
  join teams h on h.id = m.home_team_id
  join teams a on a.id = m.away_team_id
  left join competitions c on c.id = m.competition_id
  left join venues v on v.id = m.venue_id
 where m.id = %(id)s
"""

# a finished match with an outcome: scores, or (cricket) a winner or result type
_FINISHED = """
       m.status = 'completed' and m.start_time < %(before)s
   and (m.home_score is not null and m.away_score is not null or m.winner_team_id is not null or m.result_type is not null)
"""

_RESULT_COLUMNS = """
select m.id, m.start_time, m.home_team_id, m.away_team_id, m.home_score, m.away_score,
       m.winner_team_id, m.result_type, h.name as home_name, a.name as away_name, c.name as competition
  from matches m
  join teams h on h.id = m.home_team_id
  join teams a on a.id = m.away_team_id
  left join competitions c on c.id = m.competition_id
"""


def match(conn: psycopg.Connection, match_id: int) -> dict | None:
    return conn.execute(MATCH, {"id": match_id}).fetchone()


def team(conn: psycopg.Connection, team_id: int) -> dict | None:
    return conn.execute(
        "select t.id, t.name, s.code as sport from teams t join sports s on s.id = t.sport_id where t.id = %(id)s",
        {"id": team_id},
    ).fetchone()


def team_results(conn, team_id: int, before: datetime, *, format: str | None = None, venue_side: str | None = None, limit: int = 10) -> list[dict]:
    """Newest first. `venue_side` is 'home' or 'away' to keep only those."""
    side = {"home": "m.home_team_id = %(team)s", "away": "m.away_team_id = %(team)s"}.get(
        venue_side, "(m.home_team_id = %(team)s or m.away_team_id = %(team)s)"
    )
    sql = f"{_RESULT_COLUMNS} where {_FINISHED} and {side}"
    if format:
        sql += " and m.format = %(format)s"
    sql += " order by m.start_time desc, m.id desc limit %(limit)s"
    return conn.execute(sql, {"team": team_id, "before": before, "format": format, "limit": limit}).fetchall()


def head_to_head(conn, team_a: int, team_b: int, before: datetime, *, format: str | None = None) -> list[dict]:
    sql = f"""{_RESULT_COLUMNS} where {_FINISHED}
       and (m.home_team_id = %(a)s and m.away_team_id = %(b)s or m.home_team_id = %(b)s and m.away_team_id = %(a)s)"""
    if format:
        sql += " and m.format = %(format)s"
    return conn.execute(sql + " order by m.start_time desc, m.id desc", {"a": team_a, "b": team_b, "before": before, "format": format}).fetchall()


def competition_results(conn, team_id: int, competition_id: int, since: datetime, before: datetime) -> list[dict]:
    sql = f"""{_RESULT_COLUMNS} where {_FINISHED} and m.competition_id = %(competition)s and m.start_time >= %(since)s
       and (m.home_team_id = %(team)s or m.away_team_id = %(team)s) order by m.start_time"""
    return conn.execute(sql, {"team": team_id, "competition": competition_id, "since": since, "before": before}).fetchall()


def results_missing(conn, team_id: int, competition_id: int, since: datetime, before: datetime) -> int:
    """Fixtures that should have been played by now but have no stored result."""
    row = conn.execute(
        """select count(*) as n from matches m
            where m.competition_id = %(competition)s and (m.home_team_id = %(team)s or m.away_team_id = %(team)s)
              and m.start_time >= %(since)s and m.start_time < %(before)s::timestamptz - interval '1 day'
              and m.status::text not in ('cancelled', 'postponed')
              and (m.status <> 'completed' or (m.home_score is null and m.winner_team_id is null and m.result_type is null))""",
        {"team": team_id, "competition": competition_id, "since": since, "before": before},
    ).fetchone()
    return row["n"]


def stored_prediction(conn, match_id: int, kickoff: datetime) -> dict | None:
    """The newest prediction that was written before the match started."""
    return conn.execute(
        """select model_version, p_home, p_draw, p_away, exp_home_score, exp_away_score, features,
                  details -> 'factors' as factors, updated_at
             from predictions where match_id = %(id)s and updated_at < %(kickoff)s
            order by updated_at desc, id desc limit 1""",
        {"id": match_id, "kickoff": kickoff},
    ).fetchone()


# --------------------------------------------------------------------------- cricket


def venue_history(conn, venue_id: int, format: str, before: datetime) -> dict:
    return conn.execute(
        """select count(*) as matches,
                  avg(i.runs) as first_innings_runs,
                  count(m.winner_team_id) as decided,
                  count(*) filter (where m.winner_team_id <> i.batting_team_id) as chasing_wins
             from matches m
             join cricket_innings i on i.match_id = m.id and i.innings_no = 1 and not i.is_super_over
            where m.venue_id = %(venue)s and m.format = %(format)s and m.status = 'completed' and m.start_time < %(before)s""",
        {"venue": venue_id, "format": format, "before": before},
    ).fetchone()


def last_lineup(conn, team_id: int, format: str, before: datetime) -> list[dict]:
    """The players named for the team's most recent match in this format. Not a selection forecast."""
    return conn.execute(
        """with latest as (
             select m.id, m.start_time from matches m
              where m.format = %(format)s and m.start_time < %(before)s
                and exists (select 1 from match_lineups l where l.match_id = m.id and l.team_id = %(team)s)
              order by m.start_time desc, m.id desc limit 1)
           select p.id, p.name, latest.start_time as named_on
             from latest
             join match_lineups l on l.match_id = latest.id and l.team_id = %(team)s
             join players p on p.id = l.player_id
            order by l.batting_position nulls last, p.name""",
        {"team": team_id, "format": format, "before": before},
    ).fetchall()


def player(conn, player_id: int) -> dict | None:
    return conn.execute(
        "select p.id, p.name, s.code as sport from players p join sports s on s.id = p.sport_id where p.id = %(id)s",
        {"id": player_id},
    ).fetchone()


def batting(conn, player_ids: list[int], format: str, since: datetime, before: datetime) -> list[dict]:
    return conn.execute(
        """with faced as (
             select d.batter_id as player_id, d.match_id, d.innings_no,
                    sum(d.runs_batter) as runs,
                    count(*) filter (where coalesce(d.extras_kind, '') not like '%%wides%%') as balls
               from deliveries d join matches m on m.id = d.match_id
              where d.batter_id = any(%(ids)s) and m.format = %(format)s and m.start_time >= %(since)s and m.start_time < %(before)s
              group by 1, 2, 3),
           outs as (
             select d.player_out_id as player_id, count(*) as dismissals
               from deliveries d join matches m on m.id = d.match_id
              where d.player_out_id = any(%(ids)s) and d.wicket_kind not in ('retired hurt', 'retired not out')
                and m.format = %(format)s and m.start_time >= %(since)s and m.start_time < %(before)s
              group by 1)
           select f.player_id, count(*) as innings, sum(f.runs) as runs, sum(f.balls) as balls,
                  max(f.runs) as best, coalesce(max(o.dismissals), 0) as dismissals
             from faced f left join outs o on o.player_id = f.player_id
            group by f.player_id""",
        {"ids": player_ids, "format": format, "since": since, "before": before},
    ).fetchall()


def bowling(conn, player_ids: list[int], format: str, since: datetime, before: datetime) -> list[dict]:
    return conn.execute(
        """select d.bowler_id as player_id,
                  count(distinct (d.match_id, d.innings_no)) as innings,
                  count(*) filter (where d.is_legal) as balls,
                  sum(d.runs_batter + case when d.extras_kind ~ 'wides|noballs' then d.runs_extras else 0 end) as runs,
                  count(*) filter (where d.wicket_kind in ('bowled', 'caught', 'caught and bowled', 'lbw', 'stumped', 'hit wicket')) as wickets
             from deliveries d join matches m on m.id = d.match_id
            where d.bowler_id = any(%(ids)s) and m.format = %(format)s and m.start_time >= %(since)s and m.start_time < %(before)s
            group by 1""",
        {"ids": player_ids, "format": format, "since": since, "before": before},
    ).fetchall()


def player_formats(conn, player_id: int, since: datetime, before: datetime) -> list[str]:
    rows = conn.execute(
        """select distinct m.format from match_lineups l join matches m on m.id = l.match_id
            where l.player_id = %(id)s and m.format is not null and m.start_time >= %(since)s and m.start_time < %(before)s
            order by 1""",
        {"id": player_id, "since": since, "before": before},
    ).fetchall()
    return [r["format"] for r in rows]
