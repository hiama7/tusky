"""Settings, read from the environment and the project's root .env (the environment wins).

Only the values named here are read, and keys are held as SecretStr so that printing or
logging the settings cannot reveal them.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, SecretStr

ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"

Provider = Literal["openai", "google_genai", "groq", "anthropic", "fake"]
# which environment variable holds each provider's key
KEY_VARIABLES: dict[str, str] = {
    "openai": "OPENAI_API_KEY",
    "google_genai": "GOOGLE_API_KEY",
    "groq": "GROQ_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
}


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    provider: Provider = "openai"
    # no default on purpose: model names change often and each has its own price
    model: str | None = None
    api_key: SecretStr | None = None
    service_token: SecretStr | None = None
    # the ML service's PostgreSQL; it carries a password, so it is a secret
    database_url: SecretStr | None = None
    host: str = "127.0.0.1"
    port: int = Field(8100, ge=1, le=65535)
    timeout_seconds: float = Field(60, gt=0, le=600)
    max_retries: int = Field(2, ge=0, le=10)
    max_output_tokens: int = Field(3000, ge=100, le=16000)  # a ceiling; a match analysis is long
    daily_limit: int = Field(100, ge=0, le=100_000)  # generations a day; 0 stops them
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"


def load_settings(environ: Mapping[str, str] | None = None, env_file: Path | None = ROOT_ENV) -> Settings:
    from_file = dotenv_values(env_file) if env_file and env_file.exists() else {}
    merged = {**from_file, **(os.environ if environ is None else environ)}

    def value(name: str) -> str | None:
        text = (merged.get(name) or "").strip()
        return text or None

    provider = value("AI_PROVIDER") or "openai"
    # LOG_LEVEL is shared with other services, which allow names Python does not
    level = (value("LOG_LEVEL") or "INFO").upper()
    level = "WARNING" if level == "WARN" else level if level in ("DEBUG", "INFO", "WARNING", "ERROR") else "INFO"
    fields = {
        "provider": provider,
        "model": value("AI_MODEL"),
        "api_key": value(KEY_VARIABLES.get(provider, "")),
        "service_token": value("AI_SERVICE_TOKEN"),
        # DATABASE_URL is shared with other services: use it only when it is a PostgreSQL one
        "database_url": next((u for u in (value("ML_DATABASE_URL"), value("DATABASE_URL")) if u and u.startswith("postgres")), None),
        "host": value("AI_SERVICE_HOST"),
        "port": value("AI_SERVICE_PORT"),
        "timeout_seconds": value("AI_LLM_TIMEOUT_SECONDS"),
        "max_retries": value("AI_LLM_MAX_RETRIES"),
        "max_output_tokens": value("AI_MAX_OUTPUT_TOKENS"),
        "daily_limit": value("AI_DAILY_LIMIT"),
        "log_level": level,
    }
    return Settings(**{k: v for k, v in fields.items() if v is not None})
