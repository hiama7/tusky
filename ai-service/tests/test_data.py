"""Retrieval against `tusky_test`, which `npm test` creates and migrates. Skipped when it is
not reachable. Only rows made here are touched, and never the development database.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.config import load_settings
from app.database.connection import Database
from app.main import create_app
from app.services import evidence

TEST_URL = os.getenv("TUSKY_TEST_DATABASE_URL", "postgres://tusky:tusky@localhost:5433/tusky_test")
PROVIDER = "pytest-ai"
TOKEN = "t" * 40
NOW = datetime(2030, 3, 1, tzinfo=timezone.utc)
assert TEST_URL.split("?")[0].endswith("_test"), "these tests write: point them at a test database only"


def _cleanup(c):
    c.rollback()
    c.execute("delete from matches where provider = %s", (PROVIDER,))  # cascades to balls, line-ups, predictions
    for table in ("players", "venues", "teams", "competitions"):
        c.execute(f"delete from {table} where provider = %s", (PROVIDER,))
    c.commit()


@pytest.fixture(scope="module")
def conn():
    try:
        c = psycopg.connect(TEST_URL, connect_timeout=3)
        c.execute("select 1 from predictions limit 1")
    except Exception as err:  # noqa: BLE001
        pytest.skip(f"tusky_test is not available ({type(err).__name__}); run `npm test` once to create it")
    _cleanup(c)
    yield c
    _cleanup(c)
    c.close()


class Maker:
    def __init__(self, c, sport):
        self.c = c
        self.sport = c.execute("select id from sports where code = %s", (sport,)).fetchone()[0]
        self.n = 0

    def _insert(self, sql, *values):
        return self.c.execute(sql, values).fetchone()[0]

    def key(self):
        self.n += 1
        return f"{self.sport}-{self.n}"

    def competition(self, name):
        return self._insert("insert into competitions (sport_id, provider, external_id, name) values (%s,%s,%s,%s) returning id", self.sport, PROVIDER, self.key(), name)

    def team(self, name):
        return self._insert("insert into teams (sport_id, provider, external_id, name) values (%s,%s,%s,%s) returning id", self.sport, PROVIDER, self.key(), name)

    def player(self, name):
        return self._insert("insert into players (sport_id, provider, external_id, name) values (%s,%s,%s,%s) returning id", self.sport, PROVIDER, self.key(), name)

    def match(self, home, away, day, score=None, *, status=None, competition=None, **extra):
        fields = {
            "sport_id": self.sport, "provider": PROVIDER, "external_id": self.key(), "home_team_id": home, "away_team_id": away,
            "start_time": datetime.fromisoformat(day).replace(tzinfo=timezone.utc), "competition_id": competition,
            "status": status or ("completed" if score else "scheduled"),
            "home_score": score[0] if score else None, "away_score": score[1] if score else None, **extra,
        }
        columns = ", ".join(fields)
        return self._insert(f"insert into matches ({columns}) values ({', '.join(['%s'] * len(fields))}) returning id", *fields.values())


@pytest.fixture(scope="module")
def football(conn):
    make = Maker(conn, "football")
    league = make.competition("Test League")
    home, away, other = make.team("Alpha"), make.team("Beta"), make.team("Gamma")
    make.match(home, away, "2029-01-10", (1, 1), competition=league)  # last season
    make.match(home, other, "2029-08-01", (3, 0), competition=league)
    make.match(away, home, "2029-09-01", (2, 1), competition=league)
    make.match(other, home, "2029-10-01", status="scheduled", competition=league)  # played, result never stored
    target = make.match(home, away, "2030-02-01", (0, 5), competition=league)  # the match being studied
    make.match(home, away, "2030-02-20", (9, 9), competition=league)  # later: must not appear
    upcoming = make.match(away, other, "2030-05-01", competition=league)
    for match_id, written in ((target, "2030-01-31"), (target, "2030-02-02")):
        conn.execute(
            """insert into predictions (match_id, sport_id, model_version, p_home, p_draw, p_away, features, created_at, updated_at)
               values (%s, %s, %s, 0.5, 0.3, 0.2, '{"h_elo": 1500}', %s, %s)""",
            (match_id, make.sport, f"test-{written}", written, written),
        )
    conn.commit()
    return {"home": home, "away": away, "target": target, "upcoming": upcoming}


@pytest.fixture(scope="module")
def cricket(conn):
    make = Maker(conn, "cricket")
    ground = make._insert("insert into venues (sport_id, provider, external_id, name) values (%s,%s,%s,'Test Ground') returning id", make.sport, PROVIDER, make.key())
    a, b = make.team("Reds"), make.team("Blues")
    batter, bowler = make.player("A Batter"), make.player("B Bowler")
    past = make.match(a, b, "2030-01-01", status="completed", format="T20", venue_id=ground, winner_team_id=b, result_type="normal")
    conn.execute(
        """insert into cricket_innings (match_id, innings_no, batting_team_id, bowling_team_id, runs, wickets, legal_balls, extras)
           values (%s, 1, %s, %s, 150, 8, 120, 5)""",
        (past, a, b),
    )
    for player, team in ((batter, a), (bowler, b)):
        conn.execute("insert into match_lineups (match_id, team_id, player_id, source) values (%s,%s,%s,'test')", (past, team, player))
    # four, a wide (not a ball faced), two leg byes (not charged to the bowler), then bowled
    balls = [(1, 4, 0, None, True, None), (2, 0, 1, "wides", False, None), (3, 0, 2, "legbyes", True, None), (4, 0, 0, None, True, "bowled")]
    for ball, runs, extras, kind, legal, wicket in balls:
        conn.execute(
            """insert into deliveries (match_id, innings_no, over, ball, batter_id, bowler_id, runs_batter, runs_extras, runs_total,
                                       extras_kind, is_legal, wicket_kind, player_out_id)
               values (%s,1,0,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (past, ball, batter, bowler, runs, extras, runs + extras, kind, legal, wicket, batter if wicket else None),
        )
    target = make.match(a, b, "2030-02-01", format="T20", venue_id=ground)
    conn.commit()
    return {"target": target, "batter": batter, "bowler": bowler}


@pytest.fixture(scope="module")
def database():
    db = Database(TEST_URL)
    yield db
    db.close()


def gather(database, match_id, now=NOW):
    with database.connection() as c:
        return evidence.match_evidence(c, match_id, now)


def test_only_matches_before_this_one_are_used(football, database):
    e = gather(database, football["target"])
    dates = [m.date for m in e.home.recent] + [m.date for m in e.away.recent] + [m.date for m in e.head_to_head.recent]
    assert dates and all(d < "2030-02-01" for d in dates)
    assert (e.head_to_head.meetings, e.head_to_head.home_team_wins, e.head_to_head.away_team_wins, e.head_to_head.draws) == (2, 0, 1, 1)
    assert [m.outcome for m in e.home.recent] == ["L", "W", "D"]


def test_season_record_and_missing_results(football, database):
    record = gather(database, football["target"]).home.competition_record
    assert (record.played, record.won, record.lost, record.scored, record.conceded) == (2, 1, 1, 4, 2)
    assert record.results_missing == 1
    assert any("no stored result" in note for note in gather(database, football["target"]).notes)


def test_prediction_written_after_kickoff_is_ignored(football, database):
    model = gather(database, football["target"]).model
    assert model.model_version == "test-2030-01-31"
    assert (model.p_home, model.p_draw, model.p_away) == (0.5, 0.3, 0.2)
    assert model.factors is None  # a prediction stored without them
    conn_factors = psycopg.connect(TEST_URL)
    with conn_factors:
        conn_factors.execute(
            """update predictions set details = '{"factors": {"rest": 0.03}}', updated_at = updated_at
                where match_id = %s and model_version = 'test-2030-01-31'""",
            (football["target"],),
        )
    conn_factors.close()
    assert gather(database, football["target"]).model.factors == {"rest": 0.03}


def test_gaps_are_declared_and_the_hash_follows_the_facts(football, database):
    first = gather(database, football["upcoming"])
    later = gather(database, football["upcoming"], NOW + timedelta(days=1))
    assert first.model is None and "injuries_and_availability" in first.unavailable
    assert first.evidence_hash == later.evidence_hash  # only the reading time differs
    assert gather(database, football["upcoming"], datetime(2029, 8, 15, tzinfo=timezone.utc)).evidence_hash != first.evidence_hash


def test_cricket_players_and_ground(cricket, database):
    e = gather(database, cricket["target"])
    batter, bowler = e.home.players[0], e.away.players[0]
    assert (batter.runs, batter.strike_rate, batter.batting_average) == (4, 133.33, 4.0)  # 3 balls faced
    assert (bowler.wickets, bowler.economy) == (1, 10.0)  # 5 runs off 3 legal balls
    assert (e.venue_history.matches, e.venue_history.average_first_innings, e.venue_history.chasing_win_share) == (1, 150.0, 1.0)
    assert "pitch_conditions" in e.unavailable and e.home.players_named_on == "2030-01-01"
    with database.connection() as c:
        profile = evidence.player_profile(c, cricket["batter"], NOW)
    assert profile.by_format["T20"].runs == 4


def test_the_service_cannot_write(football, database):
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        with database.connection() as c:
            c.execute("delete from matches where id = %s", (football["target"],))


def api(url=TEST_URL):
    app = create_app(load_settings({"AI_SERVICE_TOKEN": TOKEN, "AI_PROVIDER": "fake", "DATABASE_URL": url}, env_file=None))
    return TestClient(app), {"X-Internal-Token": TOKEN}


def test_routes(football):
    client, auth = api()
    with client:
        assert client.get(f"/ai/data/matches/{football['target']}", headers=auth).json()["match"]["home_team"] == "Alpha"
        assert client.get(f"/ai/data/teams/{football['home']}", headers=auth).json()["facts"]["name"] == "Alpha"
        assert client.get("/ai/data/players/2000000000", headers=auth).status_code == 404
        assert client.get("/ai/data/matches/2000000000", headers=auth).status_code == 404
        assert client.get("/ai/data/matches/0", headers=auth).status_code == 422
        assert client.get("/ai/data/matches/1 or 1=1", headers=auth).status_code == 422
        assert client.get(f"/ai/data/matches/{football['target']}").status_code == 401
        assert client.get("/ai/health", headers=auth).json()["status"] == "ok"


def test_an_unreachable_database_is_reported_without_its_address():
    client, auth = api("postgres://someone:hunter2@127.0.0.1:1/none_test")
    with client:
        res = client.get("/ai/data/matches/1", headers=auth)
    assert res.status_code == 503
    assert "hunter2" not in res.text and "127.0.0.1" not in res.text


def test_analysis_route_dry_run(football):
    client, auth = api()
    with client:
        result = client.post(f"/ai/analyze/match/{football['target']}", headers=auth).json()
        assert result["status"] == "dry_run" and result["model_output"]["p_home"] == 0.5
        assert client.post(f"/ai/analyze/team/{football['home']}", headers=auth).json()["status"] == "insufficient_data"  # its matches are in the future
        assert client.post("/ai/analyze/match/2000000000", headers=auth).status_code == 404
