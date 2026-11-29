"""Asks the model for one structured answer.

A writer takes messages and a schema and returns (answer or None, input tokens, output
tokens). None means the reply did not fit the schema.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import get_args, get_origin

from langchain_core.exceptions import OutputParserException
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, ValidationError

from ..core.config import Settings
from .llm import build_chat_model

Answer = tuple[BaseModel | None, int | None, int | None]
Writer = Callable[[list[BaseMessage], type[BaseModel]], Answer]

DRY_RUN_TEXT = "Dry run: no model was called."


class LLMFailed(RuntimeError):
    """The model could not be reached or refused. The message is safe to show an admin."""

    def __init__(self, message: str, input_tokens: int | None = None, output_tokens: int | None = None):
        super().__init__(message)
        self.input_tokens, self.output_tokens = input_tokens, output_tokens


def _failure(err: Exception) -> LLMFailed:
    # only the type: provider error text can repeat parts of the request or key
    kind = type(err).__name__
    if kind == "LengthFinishReasonError":  # billed all the same, so keep the count
        usage = getattr(getattr(err, "completion", None), "usage", None)
        return LLMFailed("the reply was cut off before it finished: raise AI_MAX_OUTPUT_TOKENS",
                         getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None))
    return LLMFailed(f"the model request failed ({kind})")


def _stand_in(annotation):
    if annotation is str:
        return DRY_RUN_TEXT
    if get_origin(annotation) is list:
        return []
    if type(None) in get_args(annotation):
        return None
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return _fill(annotation)
    return get_args(annotation)[0]  # a Literal: its first choice


def _fill(schema: type[BaseModel]) -> BaseModel:
    return schema(**{name: _stand_in(field.annotation) for name, field in schema.model_fields.items()})


def dry_run(messages: list[BaseMessage], schema: type[BaseModel]) -> Answer:
    return _fill(schema), 0, 0


def build_writer(settings: Settings) -> Writer:
    """Raises LLMNotConfigured when the settings are incomplete."""
    if settings.provider == "fake":
        return dry_run
    model = build_chat_model(settings)

    def write(messages: list[BaseMessage], schema: type[BaseModel]) -> Answer:
        try:
            reply = model.with_structured_output(schema, include_raw=True).invoke(messages)
        except (ValidationError, OutputParserException):
            return None, None, None  # a reply in the wrong shape: let the workflow ask again
        except Exception as err:  # noqa: BLE001 - providers raise many types
            raise _failure(err) from err
        used = getattr(reply.get("raw"), "usage_metadata", None) or {}
        return reply.get("parsed"), used.get("input_tokens"), used.get("output_tokens")

    return write
