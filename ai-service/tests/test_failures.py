"""Bad replies from a real ChatOpenAI client (against a local stand-in), team and player
analyses with data, and what happens when parts are down or busy."""

from __future__ import annotations

import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI

from app.ai.writer import LLMFailed, build_writer
from app.analysis import service
from app.analysis.facts import player_sheet, team_sheet
from app.analysis.schemas import KeyPlayer, PlayerText, TeamText
from app.database.connection import Database
from app.services.schemas import CompetitionRecord, PlayerFigures, PlayerProfile, Record, TeamProfile

from test_analysis import NOW, SETTINGS, Scripted, team
from test_data import api
from test_store import Model, clean, client, news  # noqa: F401 - fixtures
from test_data import conn  # noqa: F401

# ---------------------------------------------------------------- replies from the provider

GOOD = json.dumps({"overview": "o", "batting": None, "bowling": None, "summary": "s"})


def completion(content, finish="stop", refusal=None):
    return httpx.Response(200, json={
        "id": "x", "object": "chat.completion", "created": 0, "model": "m",
        "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": content, "refusal": refusal}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
    })


def ask(monkeypatch, handler):
    model = ChatOpenAI(model="m", api_key="k", max_retries=0, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr("app.ai.writer.build_chat_model", lambda settings: model)
    return build_writer(SETTINGS)([HumanMessage("hello")], PlayerText)


@pytest.mark.parametrize("reply", [
    completion("Sorry, here you go: ..."),
    completion('{"a": 1}'),
    completion(None, refusal="I cannot help with that."),
])
def test_a_reply_in_the_wrong_shape_or_a_refusal_gives_no_answer_so_it_is_asked_again(monkeypatch, reply):
    assert ask(monkeypatch, lambda request: reply)[0] is None


def test_a_cut_off_reply_says_what_to_change_and_keeps_the_token_count(monkeypatch):
    with pytest.raises(LLMFailed) as err:
        ask(monkeypatch, lambda request: completion(GOOD[:20], "length"))
    assert "AI_MAX_OUTPUT_TOKENS" in str(err.value)
    assert (err.value.input_tokens, err.value.output_tokens) == (11, 7)


def timeout(request):
    raise httpx.ReadTimeout("slow", request=request)


@pytest.mark.parametrize("handler", [
    lambda request: httpx.Response(401, json={"error": {"message": "bad key sk-secret"}}),
    lambda request: httpx.Response(429, json={"error": {"message": "quota for sk-secret"}}),
    lambda request: httpx.Response(500, json={"error": {"message": "sk-secret"}}),
    lambda request: completion("", "content_filter"),
    timeout,
])
def test_provider_failures_become_one_safe_error(monkeypatch, handler):
    with pytest.raises(LLMFailed) as err:
        ask(monkeypatch, handler)
    assert "secret" not in str(err.value)


# ---------------------------------------------------------------- team and player analyses


def cricket_team():
    facts = team(1, "Reds")
    facts.side_record = facts.recent_record
    facts.competition_record = CompetitionRecord(competition="Cup", since="2026-01-01", results_missing=2,
                                                 **Record(played=3, won=1, drawn=0, lost=1, no_result=1, scored=None, conceded=None).model_dump())
    facts.players = [
        PlayerFigures(player_id=1, name="A Batter", batting_innings=9, runs=300, batting_average=37.5, strike_rate=141.2, best_score=77),
        PlayerFigures(player_id=2, name="B Bowler", bowling_innings=8, wickets=11, economy=7.4),
        PlayerFigures(player_id=3, name="C Unused"),
    ]
    facts.players_named_on = "2026-02-20"
    return TeamProfile(sport="cricket", facts=facts, unavailable={"weather": "x"}, data_as_of=NOW)


def player():
    figures = cricket_team().facts.players[0]
    return PlayerProfile(player_id=1, name="A Batter", sport="cricket", window_months=24, by_format={"T20": figures},
                         unavailable={"weather": "x"}, data_as_of=NOW)


def test_the_sheets_hold_the_figures_and_gaps():
    sheet = team_sheet(cricket_team())
    for expected in ("A Batter", "300 runs", "average 37.5", "11 wickets", "economy 7.4", "no figures in this period",
                     "no result 1", "2 fixtures have no stored result", "NOT AVAILABLE"):
        assert expected in sheet, expected
    assert "average" not in sheet.split("B Bowler")[1].splitlines()[0]
    assert "Format T20:" in player_sheet(player())


def team_text(**changes):
    base = dict(overview="Reds won their last match.", recent_form="One win from 1.", strengths=["A Batter has 300 runs."],
                weaknesses=[], key_players=[KeyPlayer(name="A Batter", reason="300 runs.")], summary="In form.")
    return TeamText(**{**base, **changes})


def test_a_team_analysis_is_kept_when_it_sticks_to_the_facts():
    result = service.analyse_team(SETTINGS, Scripted(team_text()), 1, cricket_team())
    assert (result.status, result.team_id) == ("ok", 1), result.problems
    invented = team_text(key_players=[KeyPlayer(name="Z Nobody", reason="Form.")])
    assert service.analyse_team(SETTINGS, Scripted(invented, invented), 1, cricket_team()).status == "rejected"


def test_a_player_analysis_is_kept_when_it_sticks_to_the_facts():
    good = PlayerText(overview="A Batter has 9 innings.", batting="300 runs at 37.5.", bowling=None, summary="Scores freely.")
    assert service.analyse_player(SETTINGS, Scripted(good), player()).status == "ok"
    wrong = PlayerText(overview="A Batter has 5000 runs.", batting=None, bowling=None, summary="s")
    assert service.analyse_player(SETTINGS, Scripted(wrong, wrong), player()).status == "rejected"


def test_the_player_route(conn):  # noqa: F811
    c, auth = api()
    with c:
        assert c.post("/ai/analyze/player/2000000000", headers=auth).status_code == 404


# ---------------------------------------------------------------- things down or busy


def test_two_requests_at_once_for_one_item_pay_once():
    calls = []

    def slow(messages, schema):
        calls.append(1)
        time.sleep(0.5)
        return Model()(messages, schema)

    c, auth = client(slow)
    results = []
    with c:
        threads = [threading.Thread(target=lambda: results.append(news(c, auth, number=7).json())) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    assert len(calls) == 1
    assert sorted(r["cached"] for r in results) == [False, True, True]
    assert len({r["id"] for r in results}) == 1


def test_nothing_is_paid_for_when_it_could_not_be_stored():
    model = Model()
    c, auth = client(model)
    c.app.state.store = Database("postgres://nobody:x@127.0.0.1:1/none", wait_seconds=1, read_only=False)
    with c:
        res = news(c, auth, number=8)
    assert res.status_code == 503 and model.calls == 0 and "127.0.0.1" not in res.text


def test_an_unexpected_error_tells_the_caller_nothing():
    c, auth = client(Model())

    def boom(messages, schema):
        raise ZeroDivisionError("internal detail")

    c.app.state.writer = boom
    quiet = TestClient(c.app, raise_server_exceptions=False)
    res = news(quiet, auth, number=9)
    assert res.status_code == 500 and res.json() == {"detail": "Internal error"}
