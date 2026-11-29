"""Analyses with a scripted stand-in for the model: no key, network, cost or database."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI

from app.ai.writer import DRY_RUN_TEXT, LLMFailed, build_writer, dry_run
from app.analysis import service
from app.analysis.checks import check_players, check_text
from app.analysis.facts import match_sheet
from app.analysis.probabilities import Published, shown_probabilities
from app.analysis.schemas import KeyPlayer, MatchText, NewsText, PlayerText, Side
from app.core.config import load_settings
from app.main import create_app
from app.rag.documents import Article
from app.services.schemas import (
    HeadToHead, MatchEvidence, MatchInfo, ModelOutput, PlayedMatch, PlayerProfile, Record, TeamFacts,
)

NOW = datetime(2026, 3, 1, 12, tzinfo=timezone.utc)
TOKEN = "t" * 40
HEADERS = {"X-Internal-Token": TOKEN}
GAPS = {"injuries_and_availability": "not collected", "weather": "not collected"}
SETTINGS = load_settings({"AI_PROVIDER": "openai", "AI_MODEL": "m", "OPENAI_API_KEY": "k", "AI_SERVICE_TOKEN": TOKEN}, env_file=None)


def team(team_id, name):
    played = PlayedMatch(match_id=team_id, date="2026-02-20", competition="League", home=name, away="Gamma",
                         home_score=3, away_score=1, outcome="W")
    record = Record(played=1, won=1, drawn=0, lost=0, no_result=0, scored=3, conceded=1)
    return TeamFacts(team_id=team_id, name=name, recent=[played], recent_record=record)


def evidence(model=True):
    return MatchEvidence(
        match=MatchInfo(match_id=5, sport="football", competition="League", season="2026", format=None,
                        kickoff=NOW + timedelta(days=2), status="scheduled", home_team="Alpha", away_team="Beta", venue=None),
        home=team(1, "Alpha"), away=team(2, "Beta"),
        head_to_head=HeadToHead(meetings=0, home_team_wins=0, away_team_wins=0, draws=0, no_result=0, recent=[]),
        model=ModelOutput(model_version="v1", p_home=0.524, p_draw=0.276, p_away=0.2, expected_home_score=1.6,
                          expected_away_score=0.9, features={"secret_weight": 7777}, generated_at=NOW) if model else None,
        unavailable=GAPS, notes=[], data_as_of=NOW, evidence_hash="abc",
    )


def text(**changes):
    base = dict(
        overview="Alpha host Beta in the League.", team_comparison="Both won their last match.",
        home=Side(strengths=["Scored 3 last time out."], weaknesses=["Only 1 match of evidence."]),
        away=Side(strengths=[], weaknesses=[]), key_players=[], historical="No stored meetings.",
        key_factors=["Recent results."], model_explanation="The model rates an Alpha win highest, though not by a wide margin.",
        risk_factors=["Nothing is known about injuries."], summary="Alpha are favoured by the model, far from surely.",
    )
    return MatchText(**{**base, **changes})


class Scripted:
    """Gives the prepared answers in turn and remembers what it was sent."""

    def __init__(self, *answers):
        self.answers, self.seen = list(answers), []

    def __call__(self, messages, schema):
        self.seen.append(messages)
        return self.answers.pop(0), 100, 40


def analyse(writer, model=True, articles=()):
    return service.analyse_match(SETTINGS, writer, evidence(model), list(articles))


def test_a_good_answer_is_kept_and_probabilities_come_from_the_model():
    result = analyse(Scripted(text()))
    assert (result.status, result.problems) == ("ok", [])
    assert (result.model_output.p_home, result.model_output.p_draw, result.model_output.p_away) == (0.524, 0.276, 0.2)
    assert (result.usage.attempts, result.usage.input_tokens, result.usage.output_tokens) == (1, 100, 40)
    assert result.analysis.overview.startswith("Alpha")
    assert result.probability_statement == "The model's probabilities: Alpha to win 52.4%, a draw 27.6% and Beta to win 20.0%."


def test_the_prompt_holds_the_facts_but_not_raw_model_features():
    writer = Scripted(text())
    analyse(writer)
    sent = "\n".join(m.content for m in writer.seen[0])
    assert "Alpha win: 52.4%" in sent and "NOT AVAILABLE" in sent and "7777" not in sent


@pytest.mark.parametrize("changes, reason", [
    ({"model_explanation": "The model gives Alpha 62%."}, "percentages"),
    ({"model_explanation": "The model gives Beta 52.4%."}, "percentages"),
    ({"summary": "Beta are the favourites."}, "favourite"),
    ({"overview": "Alpha have won 9 in a row."}, "numbers"),
    ({"summary": "Alpha will win."}, "promises"),
    ({"summary": "A guaranteed home victory."}, "promises"),
    ({"summary": "Confidence score: high."}, "promises"),
    ({"risk_factors": ["Beta's striker is injured."]}, "injuries"),
    ({"overview": "Heavy rain is forecast."}, "weather"),
    ({"key_players": [KeyPlayer(name="Invented Person", reason="Form.")]}, "key players"),
    ({"model_explanation": None}, "model_explanation"),
    ({"overview": "long " * 400}, "too long"),
])
def test_a_bad_answer_is_retried_and_then_withheld(changes, reason):
    writer = Scripted(text(**changes), text(**changes))
    result = analyse(writer)
    assert result.status == "rejected" and result.analysis is None
    assert any(reason in p for p in result.problems), result.problems
    assert result.usage.attempts == 2 and result.usage.input_tokens == 200
    assert "rejected" in writer.seen[1][-1].content


def test_a_second_attempt_can_succeed():
    result = analyse(Scripted(text(summary="Alpha will win."), text()))
    assert (result.status, result.usage.attempts) == ("ok", 2)


def test_a_reply_that_does_not_fit_the_structure_is_withheld():
    assert analyse(Scripted(None, None)).status == "rejected"


def test_without_a_prediction_there_is_no_explanation_of_one():
    assert analyse(Scripted(text(model_explanation=None)), model=False).status == "ok"


def article(**changes):
    base = dict(id=9, title="Alpha striker injured before Beta visit", summary="The Alpha forward hurt a knee.",
                category="Football", publisher="The Paper", published_at=NOW - timedelta(days=1))
    return Article(**{**base, **changes})


def test_news_is_fenced_cited_and_lets_the_topic_be_discussed():
    writer = Scripted(text(risk_factors=["A report says an Alpha forward is injured."]))
    result = analyse(writer, articles=[article(), article(id=10, title="Alpha later", published_at=NOW + timedelta(days=1))])
    assert result.status == "ok", result.problems
    assert [(n.ref, n.article_id) for n in result.news_used] == [("n1", 9)]
    assert "<news id=\"n1\"" in writer.seen[0][-1].content
    assert result.input_hash != analyse(Scripted(text())).input_hash


def test_the_input_hash_follows_the_inputs():
    assert analyse(Scripted(text())).input_hash == analyse(Scripted(text(overview="Different words."))).input_hash


def test_rounded_and_listed_numbers_pass():
    sheet = match_sheet(evidence(), shown_probabilities(evidence()))
    assert check_text(text(model_explanation="Expected goals 1.6 and 0.9, about 2 and 1."), sheet, GAPS) == []
    assert check_players(["Éa Player"], ["Ea Player"]) == []


def test_player_without_figures_costs_nothing():
    profile = PlayerProfile(player_id=3, name="N", sport="football", window_months=24, by_format={}, unavailable={}, data_as_of=NOW)
    writer = Scripted()
    result = service.analyse_player(SETTINGS, writer, profile)
    assert result.status == "insufficient_data" and result.usage is None and writer.seen == []


def news_text(**changes):
    base = dict(sport="football", teams=["Alpha", "Beta"], players=[], tournament=None,
                summary="The report says an Alpha forward hurt a knee.", possible_implications=["Alpha may change their attack."],
                importance="medium")
    return NewsText(**{**base, **changes})


def test_news_analysis_keeps_source_and_links_matches_by_name():
    matches = [
        service.CandidateMatch(match_id=1, home="Alpha", away="Gamma", category="Football"),
        service.CandidateMatch(match_id=2, home="Alpha", away="Beta", category="Football"),
        service.CandidateMatch(match_id=3, home="Alpha", away="Beta", category="Cricket"),
    ]
    result = service.analyse_news(SETTINGS, Scripted(news_text()), article(), matches)
    assert result.status == "ok", result.problems
    assert [m.match_id for m in result.linked_matches] == [2, 1]
    assert (result.publisher, result.published_at) == ("The Paper", NOW - timedelta(days=1))


def test_news_names_must_appear_in_the_item():
    bad = news_text(players=["Someone Famous"])
    result = service.analyse_news(SETTINGS, Scripted(bad, bad), article(), [])
    assert result.status == "rejected" and "Someone Famous" in result.problems[0]


def test_dry_run_fills_every_schema():
    for schema in (MatchText, NewsText, PlayerText):
        assert dry_run([], schema)[0]
    result = analyse(dry_run)
    assert result.status == "dry_run" and result.analysis.summary == DRY_RUN_TEXT


def test_a_failing_provider_does_not_leak_its_message(monkeypatch):
    class Broken:
        def with_structured_output(self, schema, include_raw):
            return self

        def invoke(self, messages):
            raise ValueError("bad key sk-secret-value")

    monkeypatch.setattr("app.ai.writer.build_chat_model", lambda settings: Broken())
    with pytest.raises(LLMFailed) as err:
        build_writer(SETTINGS)([], MatchText)
    assert "secret" not in str(err.value) and "ValueError" in str(err.value)


def client(**env):
    return TestClient(create_app(load_settings({"AI_SERVICE_TOKEN": TOKEN, **env}, env_file=None)))


NEWS_BODY = {"article": {"id": 1, "title": "Alpha train", "published_at": "2026-02-01T00:00:00Z"}}


def test_analysis_routes_need_the_token_and_a_configured_model():
    assert client(AI_PROVIDER="fake").post("/ai/analyze/news", json=NEWS_BODY).status_code == 401
    unconfigured = client().post("/ai/analyze/news", json=NEWS_BODY, headers=HEADERS)
    assert unconfigured.status_code == 503 and "AI_MODEL" in unconfigured.json()["detail"]
    assert client(AI_PROVIDER="fake").post("/ai/analyze/news", json=NEWS_BODY, headers=HEADERS).json()["status"] == "dry_run"


def test_a_model_failure_is_a_502():
    c = client(AI_PROVIDER="fake")

    def broken(messages, schema):
        raise LLMFailed("the model request failed (Timeout)")

    c.app.state.writer = broken
    assert c.post("/ai/analyze/news", json=NEWS_BODY, headers=HEADERS).status_code == 502


@pytest.mark.parametrize("schema", [MatchText, NewsText, PlayerText])
def test_the_openai_path_asks_for_strict_structure_and_counts_tokens(monkeypatch, schema):
    """A real ChatOpenAI against a local stand-in for the API: nothing leaves the machine."""
    sent = {}
    answer = dry_run([], schema)[0].model_dump_json()

    def reply(request):
        sent.update(json.loads(request.content))
        return httpx.Response(200, json={
            "id": "x", "object": "chat.completion", "created": 0, "model": "m",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": answer}}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
        })

    model = ChatOpenAI(model="m", api_key="k", http_client=httpx.Client(transport=httpx.MockTransport(reply)))
    monkeypatch.setattr("app.ai.writer.build_chat_model", lambda settings: model)
    parsed, used_in, used_out = build_writer(SETTINGS)([HumanMessage("hello")], schema)
    assert isinstance(parsed, schema) and (used_in, used_out) == (11, 7)
    assert sent["response_format"]["json_schema"]["strict"] is True


FACTORS = {"home_advantage": 0.097, "strength_ratings": 0.31, "scoring_form": -0.03, "rest": 0.001, "unknown_group": 5.0}


def with_factors():
    e = evidence()
    e.model.factors = FACTORS
    return e


def run(writer, published=None):
    return service.analyse_match(SETTINGS, writer, with_factors(), [], published)


def test_model_factors_are_put_into_words_without_numbers():
    writer = Scripted(text())
    result = run(writer)
    assert result.probability_basis == "model"
    assert [(f.factor, f.favours, f.strength) for f in result.model_factors] == [
        ("the strength ratings", "Alpha", "strong"), ("home advantage", "Alpha", "moderate"),
        ("recent scoring and conceding", "Beta", "slight"), ("days of rest", None, "negligible"),
    ]
    sent = writer.seen[0][-1].content
    assert "the strength ratings: strong, towards Alpha" in sent and "0.31" not in sent and "unknown_group" not in sent


def test_the_websites_matching_numbers_are_used_as_written():
    result = run(Scripted(text()), Published(team_a=52.41, draw=27.59, team_b=20.0))
    assert result.probability_basis == "model" and result.model_factors
    assert result.probability_statement == "The model's probabilities: Alpha to win 52.41%, a draw 27.59% and Beta to win 20%."


@pytest.mark.parametrize("published", [
    Published(team_a=20, draw=25, team_b=55, source="manual"),
    Published(team_a=52.4, draw=27.6, team_b=20, source="manual"),  # an admin's, even if equal
    Published(team_a=45, draw=30, team_b=25),  # an older or newer model run than the stored one
])
def test_numbers_that_are_not_the_models_get_no_explanation(published):
    writer = Scripted(text(model_explanation=None, summary="A close one."))
    result = run(writer, published)
    assert result.status == "ok", result.problems
    assert (result.probability_basis, result.model_factors) == ("published", [])
    assert result.probability_statement.startswith("Published probabilities:")
    sent = writer.seen[0][-1].content
    assert "PUBLISHED PROBABILITIES" in sent and "WHAT PUSHES" not in sent and "Expected score" not in sent
    assert result.model_output.p_home == 0.524 and result.published == published
    assert any("not the stored model's output" in note for note in result.notes)
    assert result.input_hash != run(Scripted(text())).input_hash


def test_the_favourite_follows_the_published_numbers():
    published = Published(team_a=20, draw=25, team_b=55, source="manual")
    bad = text(model_explanation=None, summary="Alpha are the favourites.")
    assert any("favourite" in p for p in run(Scripted(bad, bad), published).problems)


def test_published_numbers_work_without_a_stored_prediction():
    result = service.analyse_match(SETTINGS, Scripted(text(model_explanation=None, summary="A close one.")),
                                   evidence(model=False), [], Published(team_a=60, team_b=40))
    assert result.status == "ok", result.problems
    assert result.probability_statement == "Published probabilities: Alpha to win 60% and Beta to win 40%."


def test_published_numbers_must_add_up():
    with pytest.raises(ValueError):
        Published(team_a=60, draw=30, team_b=30)
