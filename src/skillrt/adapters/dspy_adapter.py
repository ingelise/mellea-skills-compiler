"""DSPy on the skillrt hook bus.

    import dspy
    from skillrt.adapters.dspy_adapter import GovernedLM

    dspy.configure(lm=GovernedLM("ollama_chat/granite4.1:3B", api_base="http://localhost:11434"))

Every model call the program makes emits ``generation_pre_call`` (a blocking handler can
stop it with ``BlockedError``) and ``generation_post_call`` / ``generation_error``.

Written against DSPy 3.5, where ``BaseLM.__call__`` and ``acall`` are the public entry
points. DSPy's own callbacks are not used because DSPy swallows exceptions raised in them,
which would make blocking impossible.
"""

from __future__ import annotations

from typing import Any

from skillrt.adapters._generation import Generation, missing_framework

try:
    import dspy
except ImportError as exc:  # pragma: no cover - exercised only without dspy
    raise missing_framework("dspy", "dspy") from exc

COMPONENT = "DSPy"


def prompt_text(prompt: Any) -> str:
    """The text a model call will send: a string prompt, or the messages of a Request."""
    if prompt is None:
        return ""
    if isinstance(prompt, str):
        return prompt
    parts = []
    system = getattr(prompt, "system", None)
    if isinstance(system, str):
        parts.append(system)
    for message in getattr(prompt, "messages", ()) or ():
        text = getattr(message, "text", None)
        if text:
            parts.append(str(text))
    return "\n".join(parts)


def output_text(output: Any) -> str:
    """The text a model call returned: a ``Response``, or a list of outputs."""
    text = getattr(output, "text", None)
    if isinstance(text, str):
        return text
    if isinstance(output, (list, tuple)):
        return "\n".join(
            o if isinstance(o, str) else str(o) for o in output if o is not None
        )
    return "" if output is None else str(output)


class GovernedLM(dspy.LM):
    """A ``dspy.LM`` whose calls are visible to, and blockable by, skillrt hook handlers."""

    def __call__(self, prompt: Any = None, **kwargs: Any) -> Any:
        generation = Generation(COMPONENT, prompt_text(prompt), options=_options(self, kwargs))
        generation.pre()
        try:
            result = super().__call__(prompt, **kwargs)
        except Exception as exc:
            generation.error(exc)
            raise
        generation.post(output_text(result))
        return result

    async def acall(self, prompt: Any = None, **kwargs: Any) -> Any:
        generation = Generation(COMPONENT, prompt_text(prompt), options=_options(self, kwargs))
        generation.pre()
        try:
            result = await super().acall(prompt, **kwargs)
        except Exception as exc:
            generation.error(exc)
            raise
        generation.post(output_text(result))
        return result


def _options(lm: Any, kwargs: dict) -> dict:
    options = {"model": getattr(lm, "model", None)}
    options.update({k: v for k, v in kwargs.items() if k not in ("api_key",)})
    return options
