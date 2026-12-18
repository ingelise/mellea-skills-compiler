"""Chat transports. The only network code in skillrt."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Protocol

from skillrt.backends.model_options import ModelOption

Message = Dict[str, str]


class Transport(Protocol):
    def chat(
        self,
        messages: List[Message],
        *,
        model: str,
        schema: Optional[Dict[str, Any]],
        options: Dict[str, Any],
    ) -> str: ...


def _plain_options(options: Dict[str, Any]) -> Dict[str, Any]:
    """Drop Mellea-style sentinel keys (they start with ``@@@``)."""
    return {k: v for k, v in options.items() if not str(k).startswith("@@@")}


class OllamaTransport:
    """Ollama's native ``/api/chat`` endpoint."""

    _RENAMES = {
        ModelOption.CONTEXT_WINDOW: "num_ctx",
        ModelOption.MAX_NEW_TOKENS: "num_predict",
        ModelOption.SEED: "seed",
        ModelOption.STOP_SEQUENCES: "stop",
    }

    def __init__(self, base_url: Optional[str] = None, timeout: float = 300.0):
        import httpx

        self.base_url = (
            base_url or os.environ.get("OLLAMA_HOST") or "http://localhost:11434"
        ).rstrip("/")
        self._client = httpx.Client(timeout=timeout)

    def chat(self, messages, *, model, schema, options) -> str:
        renamed = {
            self._RENAMES.get(k, k): v
            for k, v in options.items()
            if k in self._RENAMES or not str(k).startswith("@@@")
        }
        body: Dict[str, Any] = {
            "model": model,
            "stream": False,
            "options": renamed,
            "messages": messages,
            "tools": [],
        }
        if schema is not None:
            body["format"] = schema
        thinking = options.get(ModelOption.THINKING)
        if thinking is not None:
            body["think"] = thinking
        response = self._client.post(f"{self.base_url}/api/chat", json=body)
        response.raise_for_status()
        return response.json()["message"]["content"]


class OpenAITransport:
    """Any OpenAI-compatible ``/chat/completions`` endpoint (OpenAI, vLLM, ...)."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: float = 300.0,
    ):
        import httpx

        self.base_url = (
            base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
        ).rstrip("/")
        key = api_key or os.environ.get("OPENAI_API_KEY") or "EMPTY"
        self._client = httpx.Client(
            timeout=timeout, headers={"Authorization": f"Bearer {key}"}
        )

    def chat(self, messages, *, model, schema, options) -> str:
        body: Dict[str, Any] = {"model": model, "messages": messages}
        body.update(_plain_options(options))
        if ModelOption.MAX_NEW_TOKENS in options:
            body["max_completion_tokens"] = options[ModelOption.MAX_NEW_TOKENS]
        if ModelOption.SEED in options:
            body["seed"] = options[ModelOption.SEED]
        if ModelOption.STOP_SEQUENCES in options:
            body["stop"] = options[ModelOption.STOP_SEQUENCES]
        if schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.get("title", "response"),
                    "schema": schema,
                    # Mellea sends strict=true; without it a real model constrains its
                    # output differently (seen: a different query type for the same input).
                    "strict": True,
                },
            }
        response = self._client.post(f"{self.base_url}/chat/completions", json=body)
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]


def make_transport(backend_name: str, **kwargs: Any) -> Transport:
    if backend_name == "ollama":
        return OllamaTransport(**kwargs)
    if backend_name == "openai":
        return OpenAITransport(**kwargs)
    raise ValueError(
        f"skillrt supports backends 'ollama' and 'openai' (any OpenAI-compatible "
        f"server, such as vLLM). Got {backend_name!r}."
    )
