"""Pydantic AI on the skillrt hook bus.

    from pydantic_ai import Agent
    from skillrt.adapters.pydantic_ai_adapter import GovernedModel

    agent = Agent(GovernedModel(model))

Every model request emits ``generation_pre_call`` (a blocking handler can stop it with
``BlockedError``) and ``generation_post_call`` / ``generation_error``. For streamed
requests the post event is emitted when the stream is closed.

Written against pydantic-ai 2.x, using only the public ``WrapperModel`` class.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from skillrt.adapters._generation import Generation, missing_framework

try:
    from pydantic_ai.models.wrapper import WrapperModel
except ImportError as exc:  # pragma: no cover - exercised only without pydantic-ai
    raise missing_framework("pydantic-ai-slim", "pydantic-ai") from exc

COMPONENT = "PydanticAI"
_INPUT_PARTS = ("SystemPromptPart", "UserPromptPart")


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, (list, tuple)):
        return "\n".join(c for c in content if isinstance(c, str))
    return ""


def messages_text(messages: Any) -> str:
    """Text the request sends: system and user prompt parts of every message."""
    texts = []
    for message in messages or ():
        for part in getattr(message, "parts", ()) or ():
            if type(part).__name__ in _INPUT_PARTS:
                text = _content_text(getattr(part, "content", None))
                if text:
                    texts.append(text)
    return "\n".join(texts)


def response_text(response: Any) -> str:
    """Text the model returned: the text parts of a ``ModelResponse``."""
    return "\n".join(
        part.content
        for part in getattr(response, "parts", ()) or ()
        if type(part).__name__ == "TextPart" and isinstance(part.content, str)
    )


class GovernedModel(WrapperModel):
    """Wraps a Pydantic AI model so its requests pass through skillrt hook handlers."""

    async def request(self, messages: Any, model_settings: Any, model_request_parameters: Any) -> Any:
        generation = Generation(COMPONENT, messages_text(messages), options=self._options(model_settings))
        generation.pre()
        try:
            response = await super().request(messages, model_settings, model_request_parameters)
        except Exception as exc:
            generation.error(exc)
            raise
        generation.post(response_text(response))
        return response

    @asynccontextmanager
    async def request_stream(
        self, messages: Any, model_settings: Any, model_request_parameters: Any, run_context: Any = None
    ):
        generation = Generation(COMPONENT, messages_text(messages), options=self._options(model_settings))
        generation.pre()
        try:
            async with super().request_stream(
                messages, model_settings, model_request_parameters, run_context
            ) as stream:
                yield stream
        except Exception as exc:
            generation.error(exc)
            raise
        generation.post(response_text(stream.get()))

    def _options(self, model_settings: Any) -> dict:
        options = {"model": getattr(self.wrapped, "model_name", None)}
        if model_settings:
            options.update(dict(model_settings))
        return options
