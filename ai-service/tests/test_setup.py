"""Configuration, model choice and the service's authentication. No network, no real key."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.ai.llm import LLMNotConfigured, build_chat_model
from app.core.config import load_settings
from app.main import create_app

TOKEN = "t" * 40


def settings(**environ):
    return load_settings(environ, env_file=None)


def client(**environ):
    return TestClient(create_app(settings(**environ)), raise_server_exceptions=False)


def test_defaults_and_overrides():
    s = settings()
    assert (s.provider, s.model, s.host, s.port) == ("openai", None, "127.0.0.1", 8100)
    s = settings(AI_PROVIDER="groq", AI_MODEL="some-model", GROQ_API_KEY="gk-test", OPENAI_API_KEY="sk-other", AI_SERVICE_PORT="9000")
    assert (s.provider, s.model, s.port) == ("groq", "some-model", 9000)
    assert s.api_key.get_secret_value() == "gk-test"  # the chosen provider's key, not another's


def test_secrets_do_not_appear_when_settings_are_printed():
    s = settings(OPENAI_API_KEY="sk-very-secret", AI_SERVICE_TOKEN=TOKEN)
    assert "sk-very-secret" not in repr(s) + str(s) + s.model_dump_json()
    assert TOKEN not in repr(s) + str(s) + s.model_dump_json()


def test_environment_wins_over_the_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("AI_MODEL=from-file\nOPENAI_API_KEY=file-key\nLOG_LEVEL=trace\n", encoding="utf-8")
    s = load_settings({"AI_MODEL": "from-environment"}, env_file=env_file)
    assert (s.model, s.api_key.get_secret_value(), s.log_level) == ("from-environment", "file-key", "INFO")


@pytest.mark.parametrize("value", ["warn", "warning", "WARNING"])
def test_log_level_names(value):
    assert settings(LOG_LEVEL=value).log_level == "WARNING"


def test_an_unknown_provider_is_rejected():
    with pytest.raises(ValueError):
        settings(AI_PROVIDER="somebody")


def test_model_needs_a_name_and_a_key():
    with pytest.raises(LLMNotConfigured, match="AI_MODEL"):
        build_chat_model(settings(OPENAI_API_KEY="sk-test"))
    with pytest.raises(LLMNotConfigured, match="OPENAI_API_KEY"):
        build_chat_model(settings(AI_MODEL="some-model"))


def test_openai_model_is_built_without_calling_out():
    model = build_chat_model(settings(AI_MODEL="some-model", OPENAI_API_KEY="sk-test", AI_LLM_MAX_RETRIES="3"))
    assert type(model).__name__ == "ChatOpenAI"
    assert model.max_retries == 3
    assert "sk-test" not in repr(model)


def test_a_provider_whose_package_is_missing_says_so():
    with pytest.raises(LLMNotConfigured, match="langchain-groq"):
        build_chat_model(settings(AI_PROVIDER="groq", AI_MODEL="m", GROQ_API_KEY="k"))


def test_fake_model_answers_without_a_key():
    assert build_chat_model(settings(AI_PROVIDER="fake")).invoke("hello").content


def test_liveness_is_open_and_says_nothing_else():
    assert client().get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("configured, sent", [(None, TOKEN), ("short", "short"), (TOKEN, None), (TOKEN, "wrong" * 8), (TOKEN, "é" * 40)])
def test_protected_routes_refuse(configured, sent):
    environ = {"AI_SERVICE_TOKEN": configured} if configured else {}
    headers = {"X-Internal-Token": sent.encode("utf-8")} if sent else {}
    assert client(**environ).get("/ai/health", headers=headers).status_code == 401


def test_health_reports_a_missing_model_without_leaking_the_key():
    res = client(AI_SERVICE_TOKEN=TOKEN, OPENAI_API_KEY="sk-very-secret").get("/ai/health", headers={"X-Internal-Token": TOKEN})
    assert res.json()["status"] == "degraded"
    assert res.json()["llm"] == {"provider": "openai", "model": None, "configured": False, "problem": "AI_MODEL is not set"}
    assert "sk-very-secret" not in res.text


def test_health_is_degraded_without_a_database():
    res = client(AI_SERVICE_TOKEN=TOKEN, AI_PROVIDER="fake").get("/ai/health", headers={"X-Internal-Token": TOKEN})
    assert res.json()["status"] == "degraded"
    assert res.json()["database"] == {"configured": False, "reachable": False}


def test_interactive_docs_are_off():
    c = client()
    assert [c.get(path).status_code for path in ("/docs", "/redoc", "/openapi.json")] == [404, 404, 404]
