"""``start_session`` and the instruct / validate / repair loop."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel

from skillrt._hooks import HookBus, get_bus
from skillrt._prompts import Instruction, render_jinja_string, render_judge
from skillrt._transport import Transport, make_transport
from skillrt._types import ModelOutputThunk, SimpleContext, ValidationResult
from skillrt.backends.model_options import ModelOption
from skillrt.events import EventKind, LLMEvent
from skillrt.stdlib.requirements import Requirement, reqify
from skillrt.stdlib.sampling import RejectionSamplingStrategy

# Same default as Mellea. Shared and stateless.
_DEFAULT_STRATEGY = RejectionSamplingStrategy(loop_budget=2)
_UNSUPPORTED = object()


def _ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000.0


class Session:
    def __init__(
        self,
        backend_name: str,
        model_id: str,
        *,
        transport: Optional[Transport] = None,
        model_options: Optional[Dict[str, Any]] = None,
        bus: Optional[HookBus] = None,
        **backend_kwargs: Any,
    ):
        self.backend_name = backend_name
        self.model_id = str(model_id)
        self.model_options = dict(model_options or {})
        self.session_id = uuid.uuid4().hex
        self._bus = bus or get_bus()
        self._transport = transport or make_transport(backend_name, **backend_kwargs)

    def __enter__(self) -> "Session":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    # ── Public API ──────────────────────────────────────────────────

    def instruct(
        self,
        description: str,
        *,
        requirements: Optional[List[Any]] = None,
        icl_examples: Optional[List[str]] = None,
        grounding_context: Optional[Dict[str, Any]] = None,
        user_variables: Optional[Dict[str, str]] = None,
        prefix: Optional[str] = None,
        output_prefix: Optional[str] = None,
        strategy: Any = _DEFAULT_STRATEGY,
        return_sampling_results: bool = False,
        format: Optional[type[BaseModel]] = None,
        model_options: Optional[Dict[str, Any]] = None,
        tool_calls: bool = False,
        images: Any = None,
        audio: Any = None,
    ) -> ModelOutputThunk:
        for name, value in (
            ("return_sampling_results", return_sampling_results),
            ("tool_calls", tool_calls),
            ("images", images),
            ("audio", audio),
        ):
            if value:
                raise NotImplementedError(f"skillrt does not support instruct({name}=...)")

        reqs = [reqify(r) for r in (requirements or [])]
        examples = list(icl_examples or [])
        grounding = {k: str(v) for k, v in (grounding_context or {}).items()}
        if user_variables is not None:
            description = render_jinja_string(user_variables, description)
            if prefix is not None:
                prefix = render_jinja_string(user_variables, prefix)
            reqs = [_render_requirement(user_variables, r) for r in reqs]
            examples = [render_jinja_string(user_variables, e) for e in examples]
            grounding = {
                k: render_jinja_string(user_variables, v) for k, v in grounding.items()
            }
        action = Instruction(
            description=description,
            requirements=reqs,
            icl_examples=examples,
            grounding_context=grounding,
            prefix=prefix,
            output_prefix=output_prefix,
        )
        return self.act(
            action, reqs if strategy is not None else None, strategy, format, model_options
        )

    def act(
        self,
        action: Any,
        requirements: Optional[List[Requirement]],
        strategy: Any,
        format: Optional[type[BaseModel]],
        model_options: Optional[Dict[str, Any]],
    ) -> ModelOutputThunk:
        """Run ``action`` through generate, validate and repair. Emits component events."""
        options = {**self.model_options, **(model_options or {})}
        request_id = uuid.uuid4().hex
        base = dict(
            session_id=self.session_id,
            request_id=request_id,
            component_type=action.component_type,
        )
        start = time.perf_counter()
        self._bus.emit(LLMEvent(EventKind.COMPONENT_PRE, **base))
        try:
            thunk = self._sample(action, requirements, strategy, format, options, request_id)
        except BaseException as exc:
            self._bus.emit(LLMEvent(EventKind.COMPONENT_POST_ERROR, error=str(exc), **base))
            raise
        self._bus.emit(
            LLMEvent(EventKind.COMPONENT_POST_OK, latency_ms=_ms(start), **base)
        )
        return thunk

    # ── Internals ───────────────────────────────────────────────────

    def _sample(
        self,
        action: Any,
        requirements: Optional[List[Requirement]],
        strategy: Any,
        format: Optional[type[BaseModel]],
        options: Dict[str, Any],
        request_id: str,
    ) -> ModelOutputThunk:
        if strategy is None:
            return self._generate(action, format, options, request_id)

        reqs = (
            [reqify(r) for r in strategy.requirements]
            if strategy.requirements is not None
            else list(requirements or [])
        )
        attempts: List[Tuple[Any, ModelOutputThunk]] = []
        for i in range(strategy.loop_budget):
            thunk = self._generate(action, format, options, request_id)
            attempts.append((action, thunk))
            results = self._validate(reqs, thunk, options, request_id)
            if all(bool(v) for _, v in results):
                return thunk
            if i == strategy.loop_budget - 1:
                break
            failed = [(r, v) for r, v in results if not bool(v)]
            action = strategy.repair(action, failed)
        return attempts[strategy.select_from_failure(attempts)][1]

    def _validate(
        self,
        reqs: List[Requirement],
        thunk: ModelOutputThunk,
        options: Dict[str, Any],
        request_id: str,
    ) -> List[Tuple[Requirement, ValidationResult]]:
        ctx = SimpleContext([thunk])
        results = []
        for r in reqs:
            result = r.validate(
                lambda requirement, output: self._judge(
                    requirement, output, options, request_id
                ),
                ctx,
            )
            results.append((r, result))
        self._emit_validation([res for _, res in results], request_id)
        return results

    def _emit_validation(self, results: List[ValidationResult], request_id: str = "") -> None:
        """One event per validation round, like Mellea's ``validation_post_check``."""
        failed = [res for res in results if not bool(res)]
        self._bus.emit(
            LLMEvent(
                EventKind.VALIDATION,
                session_id=self.session_id,
                request_id=request_id,
                passed=not failed,
                reason="; ".join(res.reason for res in failed if res.reason),
            )
        )

    def _judge(
        self, requirement: Requirement, output: str, options: Dict[str, Any], request_id: str
    ) -> str:
        text = render_judge(output, requirement.description)
        return self._chat(
            text, None, options, request_id, validation=True, preview=None, component="Requirement"
        ).value or ""

    def _generate(
        self,
        action: Any,
        format: Optional[type[BaseModel]],
        options: Dict[str, Any],
        request_id: str,
    ) -> ModelOutputThunk:
        preview = action.preview()
        return self._chat(
            action.render(self.model_id),
            format,
            options,
            request_id,
            validation=False,
            preview=preview,
            component=action.component_type,
        )

    def _chat(
        self,
        text: str,
        format: Optional[type[BaseModel]],
        options: Dict[str, Any],
        request_id: str,
        *,
        validation: bool,
        preview: Optional[Dict[str, Any]],
        component: str,
    ) -> ModelOutputThunk:
        generation_id = uuid.uuid4().hex
        messages: List[Dict[str, str]] = []
        system = options.get(ModelOption.SYSTEM_PROMPT, "")
        if system != "":
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": text})

        common = dict(
            generation_id=generation_id,
            session_id=self.session_id,
            request_id=request_id,
        )
        pre = dict(is_validation_call=validation, component_type=component, model_options=dict(options))
        if preview is not None:
            pre["input_preview"] = preview
            pre["input_text"] = _guardian_text(component, preview)
        self._bus.emit(LLMEvent(EventKind.GENERATION_PRE, **common, **pre))

        schema = format.model_json_schema() if format is not None else None
        start = time.perf_counter()
        try:
            content = self._transport.chat(
                messages, model=self.model_id, schema=schema, options=options
            )
        except Exception as exc:
            self._bus.emit(LLMEvent(EventKind.GENERATION_ERROR, error=str(exc), **common))
            raise
        thunk = ModelOutputThunk(content)
        self._bus.emit(
            LLMEvent(
                EventKind.GENERATION_POST,
                input_text=text,
                output_text=content,
                is_validation_call=validation,
                latency_ms=_ms(start),
                **common,
            )
        )
        return thunk


def _guardian_text(component: str, preview: Dict[str, Any]) -> str:
    """The text Guardian judges for an input component (matches the Mellea adapter)."""
    if component == "SyncGenerativeStub":
        return str(preview["arguments"])
    cleaned = {k: v for k, v in preview.items() if v}
    return json.dumps(cleaned, default=lambda x: str(x), indent=2)


def _render_requirement(variables: Dict[str, str], r: Requirement) -> Requirement:
    import copy

    if r.description is None:
        return r
    clone = copy.copy(r)
    clone.description = render_jinja_string(variables, r.description)
    return clone


def start_session(
    backend_name: str = "ollama",
    model_id: str = "granite4.1:3b",
    ctx: Any = None,
    *,
    model_options: Optional[Dict[str, Any]] = None,
    **backend_kwargs: Any,
) -> Session:
    """Create a session. ``ctx`` is accepted for signature parity and ignored.

    Each ``instruct`` call is independent, as with Mellea's default
    ``SimpleContext``.
    """
    return Session(backend_name, model_id, model_options=model_options, **backend_kwargs)
