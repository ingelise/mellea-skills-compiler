"""Shared event emission for framework adapters."""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict, Optional

from skillrt._hooks import HookBus, get_bus
from skillrt.events import EventKind, LLMEvent


class Generation:
    """One model call: ``pre()`` (may raise ``BlockedError``), then ``post()`` or ``error()``."""

    def __init__(
        self,
        component: str,
        input_text: str,
        *,
        options: Optional[Dict[str, Any]] = None,
        bus: Optional[HookBus] = None,
    ) -> None:
        self.component = component
        self.input_text = input_text
        self.options = dict(options or {})
        self.bus = bus or get_bus()
        self.ids = dict(
            generation_id=uuid.uuid4().hex,
            session_id=uuid.uuid4().hex,
            request_id=uuid.uuid4().hex,
        )
        self._start = time.perf_counter()

    def pre(self) -> None:
        self._start = time.perf_counter()
        self.bus.emit(
            LLMEvent(
                EventKind.GENERATION_PRE,
                input_text=self.input_text,
                input_preview={"prompt": self.input_text},
                is_validation_call=False,
                component_type=self.component,
                model_options=self.options,
                **self.ids,
            )
        )

    def post(self, output_text: str) -> None:
        self.bus.emit(
            LLMEvent(
                EventKind.GENERATION_POST,
                input_text=self.input_text,
                output_text=output_text,
                is_validation_call=False,
                latency_ms=(time.perf_counter() - self._start) * 1000.0,
                **self.ids,
            )
        )

    def error(self, exc: BaseException) -> None:
        self.bus.emit(LLMEvent(EventKind.GENERATION_ERROR, error=str(exc), **self.ids))


def missing_framework(name: str, extra: str) -> ImportError:
    return ImportError(
        f"{name} is not installed. Install it with `pip install {name}` "
        f"(or `pip install 'mellea-skills-compiler[{extra}]'`)."
    )
