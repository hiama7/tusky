"""The chat model, chosen by configuration so that the provider can be changed without code.

Building a model makes no network call; a wrong key or model name only shows up on the
first real request.
"""

from __future__ import annotations

import os

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from ..core.config import KEY_VARIABLES, Settings

# LangSmith tracing would send prompts to another outside service: off unless chosen.
os.environ.setdefault("LANGSMITH_TRACING", "false")


class LLMNotConfigured(RuntimeError):
    """The settings do not describe a usable model. The message is safe to show an admin."""


def build_chat_model(settings: Settings) -> BaseChatModel:
    if settings.provider == "fake":  # for tests and dry runs: no network, no cost
        return FakeListChatModel(responses=["This is a fake model reply."])
    if not settings.model:
        raise LLMNotConfigured("AI_MODEL is not set")
    if not settings.api_key:
        raise LLMNotConfigured(f"{KEY_VARIABLES[settings.provider]} is not set")
    try:
        return init_chat_model(
            settings.model,
            model_provider=settings.provider,
            api_key=settings.api_key.get_secret_value(),
            timeout=settings.timeout_seconds,
            max_retries=settings.max_retries,
            max_tokens=settings.max_output_tokens,
        )
    except ImportError as err:
        package = "langchain-" + settings.provider.replace("_", "-")
        raise LLMNotConfigured(f"the {package} package is not installed") from err
