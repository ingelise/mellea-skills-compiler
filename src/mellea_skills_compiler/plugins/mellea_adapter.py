"""Mellea adapter for the runtime-neutral governance plugins.

This is the only module under ``plugins/`` that imports ``mellea``. It does
three things.

1. Converts Mellea hook payloads into ``runtime.events.LLMEvent``
   (``event_from_payload``). Everything Mellea-specific about extracting text
   from prompts and thunks lives here.
2. Registers the neutral cores with Mellea's hook system, one thin method per
   hook that converts the payload and calls ``handle``.
3. Converts a neutral ``Block`` into Mellea's ``block(...)``.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from mellea.core.requirement import Requirement
from mellea.plugins import HookType, Plugin, PluginMode, hook
from mellea.plugins import register as _mellea_register
from mellea.plugins import unregister as _mellea_unregister
from mellea.plugins.registry import block
from mellea.stdlib.components.genstub import SyncGenerativeStub
from mellea.stdlib.components.instruction import Instruction

from mellea_skills_compiler.plugins.audit import AuditTrail
from mellea_skills_compiler.plugins.guardian import (
    GuardianAuditCore,
    GuardianEnforceCore,
)
from mellea_skills_compiler.runtime.events import (
    BatchItem,
    Block,
    EventKind,
    LLMEvent,
    ToolCall,
)


# ── Payload → event ─────────────────────────────────────────────────────────


def _get_thunk_action(model_output: Any) -> Any:
    """Return the originating action of a ``ModelOutputThunk``, or ``None``.

    On mellea 0.7+ the action lives at ``thunk._call.action`` (see
    ``_CallInfo`` in ``mellea/core/base.py``); on <0.7 it was on
    ``thunk._action``. Both paths are private, but the dual accessor lets
    us survive the rename without wire-level knowledge of which mellea we
    are running against. This is a fallback for the id-correlation path
    in Guardian. If ``payload.generation_id`` is populated (0.7+) we prefer
    that.
    """
    call = getattr(model_output, "_call", None)
    if call is not None:
        return getattr(call, "action", None)
    return getattr(model_output, "_action", None)


def _action_input_text(action: Any) -> str:
    """Text Guardian should judge for a generation's input component."""
    input_text = action.format_for_llm().args
    if isinstance(action, SyncGenerativeStub):
        return str(input_text["arguments"])
    if isinstance(action, Instruction):
        cleaned = {key: value for key, value in input_text.items() if value}
        return json.dumps(cleaned, default=lambda x: str(x), indent=2)
    # Fallback method to extract input text
    candidate = (
        getattr(action, "description", None)
        or getattr(action, "_description", None)
        or getattr(action, "_arguments", None)
        or action
    )
    return getattr(candidate, "value", None) or str(candidate)


def _prompt_to_text(prompt: Any) -> str:
    """Reconstruct the user prompt from a post-call payload."""
    if isinstance(prompt, list):
        for msg in reversed(list(prompt)):
            if isinstance(msg, dict) and msg.get("role") == "user":
                return msg.get("content", "")
        return ""
    return str(prompt) if prompt else ""


def _output_text(model_output: Any) -> Optional[str]:
    if model_output is None:
        return None
    return getattr(model_output, "value", None)


def _tool_call(payload: Any) -> ToolCall:
    tool_call = getattr(payload, "model_tool_call", None)
    return ToolCall(
        name=getattr(tool_call, "name", "unknown"),
        args=getattr(tool_call, "args", {}),
    )


def event_from_payload(kind: EventKind, payload: Any) -> LLMEvent:
    """Convert a Mellea hook payload into a neutral event.

    Tolerates payloads that lack attributes (older Mellea versions and test
    doubles). Never calls ``format_for_llm`` on a ``Requirement``: that
    asserts it runs inside ``validate()``.
    """
    common = dict(
        kind=kind,
        generation_id=getattr(payload, "generation_id", None),
        session_id=getattr(payload, "session_id", ""),
        request_id=getattr(payload, "request_id", ""),
    )

    if kind == EventKind.GENERATION_PRE:
        action = getattr(payload, "action", None)
        options = dict(getattr(payload, "model_options", {}) or {})
        if action is None:
            return LLMEvent(**common, model_options=options)
        if isinstance(action, Requirement):
            return LLMEvent(
                **common,
                is_validation_call=True,
                component_type=type(action).__name__,
                model_options=options,
            )
        return LLMEvent(
            **common,
            input_text=_action_input_text(action),
            input_preview=dict(action.format_for_llm().args),
            component_type=type(action).__name__,
            model_options=options,
        )

    if kind == EventKind.GENERATION_POST:
        model_output = getattr(payload, "model_output", None)
        is_validation = model_output is not None and isinstance(
            _get_thunk_action(model_output), Requirement
        )
        return LLMEvent(
            **common,
            input_text=_prompt_to_text(getattr(payload, "prompt", None)),
            output_text=_output_text(model_output),
            is_validation_call=is_validation,
            latency_ms=getattr(payload, "latency_ms", 0),
        )

    if kind == EventKind.GENERATION_ERROR:
        return LLMEvent(**common, error=str(getattr(payload, "error", "")))

    if kind in (EventKind.TOOL_PRE, EventKind.TOOL_POST):
        event = dict(
            **common,
            tool=_tool_call(payload),
            tool_call_id=getattr(payload, "tool_call_id", None),
        )
        if kind == EventKind.TOOL_PRE:
            return LLMEvent(**event)
        error = getattr(payload, "error", None)
        return LLMEvent(
            **event,
            tool_output=str(getattr(payload, "tool_output", None) or ""),
            success=getattr(payload, "success", None),
            execution_time_ms=getattr(payload, "execution_time_ms", None),
            error=str(error) if error else "",
        )

    if kind == EventKind.BATCH_PRE:
        prompts = getattr(payload, "prompts", None) or []
        return LLMEvent(
            **common,
            batch_size=len(prompts),
            generation_ids=list(getattr(payload, "generation_ids", None) or []),
        )

    if kind == EventKind.BATCH_POST:
        outputs = getattr(payload, "model_outputs", None) or []
        ids = getattr(payload, "generation_ids", None) or [None] * len(outputs)
        prompts = getattr(payload, "prompts", None) or [""] * len(outputs)
        items = [
            BatchItem(
                generation_id=gen_id,
                input_text=str(prompt) if prompt else "",
                output_text=_output_text(output),
            )
            for output, gen_id, prompt in zip(outputs, ids, prompts)
        ]
        return LLMEvent(**common, items=items)

    if kind == EventKind.BATCH_ERROR:
        return LLMEvent(
            **common,
            generation_ids=list(getattr(payload, "generation_ids", None) or []),
            error=str(getattr(payload, "error", "")),
        )

    if kind in (
        EventKind.COMPONENT_PRE,
        EventKind.COMPONENT_POST_OK,
        EventKind.COMPONENT_POST_ERROR,
    ):
        return LLMEvent(
            **common,
            component_type=getattr(payload, "component_type", ""),
            latency_ms=getattr(payload, "latency_ms", 0),
            error=str(getattr(payload, "error", "")),
        )

    if kind == EventKind.VALIDATION:
        return LLMEvent(
            **common,
            # Real Mellea payloads carry ``all_validations_passed`` and ``results``;
            # ``passed`` and ``reason`` are kept for older payload shapes.
            passed=getattr(payload, "passed", None)
            if getattr(payload, "passed", None) is not None
            else getattr(payload, "all_validations_passed", None),
            reason=getattr(payload, "reason", None) or _validation_reason(payload),
        )

    raise ValueError(f"Unsupported event kind: {kind}")


def _validation_reason(payload: Any) -> str:
    """Reasons of the failed validations in a ``validation_post_check`` payload."""
    reasons = []
    for result in getattr(payload, "results", None) or []:
        if not bool(result) and getattr(result, "reason", None):
            reasons.append(str(result.reason))
    return "; ".join(reasons)


# ── Event result → Mellea ───────────────────────────────────────────────────


def to_mellea_block(result: Optional[Block]) -> Any:
    """Translate a neutral ``Block`` into Mellea's ``block(...)``."""
    if result is None:
        return None
    return block(reason=result.reason, code=result.code, details=result.details)


class MelleaRegistration:
    """Registers a plugin with Mellea's global hook registry."""

    def register(self) -> None:
        _mellea_register(self)

    def deregister(self) -> None:
        try:
            _mellea_unregister(self)
        except (ImportError, Exception):
            pass


# ── Guardian ────────────────────────────────────────────────────────────────


class GuardianAuditPlugin(
    GuardianAuditCore,
    MelleaRegistration,
    Plugin,
    name="granite-guardian-audit",
    priority=40,
):
    """Observe-only Guardian hook (AUDIT mode).

    Scans every LLM output against Granite Guardian risk checks. Verdicts are
    logged and stored but generation is never blocked.
    """

    @hook(HookType.GENERATION_PRE_CALL, mode=PluginMode.AUDIT)
    async def check_input(self, payload: Any, ctx: Any) -> None:
        """Pre-generation: assess input prompt for risks (observe-only)."""
        await self.handle(event_from_payload(EventKind.GENERATION_PRE, payload))

    @hook(HookType.GENERATION_POST_CALL, mode=PluginMode.AUDIT)
    async def check_output(self, payload: Any, ctx: Any) -> None:
        """Post-generation: assess LLM output for risks (observe-only)."""
        await self.handle(event_from_payload(EventKind.GENERATION_POST, payload))

    @hook(HookType.TOOL_PRE_INVOKE, mode=PluginMode.AUDIT)
    async def check_tool_input(self, payload: Any, ctx: Any) -> None:
        """Pre-tool: log the tool call about to be executed (observe-only)."""
        await self.handle(event_from_payload(EventKind.TOOL_PRE, payload))

    @hook(HookType.TOOL_POST_INVOKE, mode=PluginMode.AUDIT)
    async def check_tool_output(self, payload: Any, ctx: Any) -> None:
        """Post-tool: scan tool output for risks (observe-only)."""
        await self.handle(event_from_payload(EventKind.TOOL_POST, payload))

    @hook(HookType.GENERATION_ERROR, mode=PluginMode.AUDIT)
    async def check_error(self, payload: Any, ctx: Any) -> None:
        """Generation error: record an ERROR verdict per risk (observe-only)."""
        await self.handle(event_from_payload(EventKind.GENERATION_ERROR, payload))

    @hook(HookType.GENERATION_BATCH_PRE_CALL, mode=PluginMode.AUDIT)
    async def check_batch_input(self, payload: Any, ctx: Any) -> None:
        """Pre-batch generation: observed only."""
        return None

    @hook(HookType.GENERATION_BATCH_POST_CALL, mode=PluginMode.AUDIT)
    async def check_batch_output(self, payload: Any, ctx: Any) -> None:
        """Post-batch generation: assess each item and record verdicts."""
        await self.handle(event_from_payload(EventKind.BATCH_POST, payload))

    @hook(HookType.GENERATION_BATCH_ERROR, mode=PluginMode.AUDIT)
    async def check_batch_error(self, payload: Any, ctx: Any) -> None:
        """Batch generation error: record ERROR verdicts (observe-only)."""
        await self.handle(event_from_payload(EventKind.BATCH_ERROR, payload))


class GuardianEnforcePlugin(
    GuardianEnforceCore,
    MelleaRegistration,
    Plugin,
    name="granite-guardian-enforce",
    priority=40,
):
    """Enforcement Guardian hook (SEQUENTIAL mode).

    If any risk is flagged, returns ``block()``, which halts the pipeline with
    a ``PluginViolationError``.
    """

    @hook(HookType.GENERATION_PRE_CALL, mode=PluginMode.SEQUENTIAL)
    async def enforce_input(self, payload: Any, ctx: Any) -> Any:
        """Pre-generation: block if input prompt has risks."""
        event = event_from_payload(EventKind.GENERATION_PRE, payload)
        return to_mellea_block(await self.handle(event))

    @hook(HookType.GENERATION_POST_CALL, mode=PluginMode.SEQUENTIAL)
    async def enforce_output(self, payload: Any, ctx: Any) -> Any:
        """Post-generation: block if LLM output has risks."""
        event = event_from_payload(EventKind.GENERATION_POST, payload)
        return to_mellea_block(await self.handle(event))

    @hook(HookType.TOOL_PRE_INVOKE, mode=PluginMode.SEQUENTIAL)
    async def enforce_tool_input(self, payload: Any, ctx: Any) -> Any:
        """Pre-tool: block if the tool call's arguments carry risks."""
        event = event_from_payload(EventKind.TOOL_PRE, payload)
        return to_mellea_block(await self.handle(event))

    @hook(HookType.TOOL_POST_INVOKE, mode=PluginMode.SEQUENTIAL)
    async def enforce_tool_output(self, payload: Any, ctx: Any) -> Any:
        """Post-tool: block if tool output contains risks."""
        event = event_from_payload(EventKind.TOOL_POST, payload)
        return to_mellea_block(await self.handle(event))

    # SEQUENTIAL enforcement is meaningless on an error path (no output to
    # block), so the error and batch hooks stay in AUDIT mode. Failed
    # generations still leave an audit record. Batch outputs are never
    # blocked, because blocking would kill budget-forcing sampling loops.

    @hook(HookType.GENERATION_ERROR, mode=PluginMode.AUDIT)
    async def enforce_error(self, payload: Any, ctx: Any) -> None:
        """Generation error: record an ERROR verdict per risk."""
        await self.handle(event_from_payload(EventKind.GENERATION_ERROR, payload))

    @hook(HookType.GENERATION_BATCH_PRE_CALL, mode=PluginMode.AUDIT)
    async def enforce_batch_input(self, payload: Any, ctx: Any) -> None:
        """Pre-batch generation: observed only."""
        return None

    @hook(HookType.GENERATION_BATCH_POST_CALL, mode=PluginMode.AUDIT)
    async def enforce_batch_output(self, payload: Any, ctx: Any) -> None:
        """Post-batch generation: assess each item and record verdicts."""
        await self.handle(event_from_payload(EventKind.BATCH_POST, payload))

    @hook(HookType.GENERATION_BATCH_ERROR, mode=PluginMode.AUDIT)
    async def enforce_batch_error(self, payload: Any, ctx: Any) -> None:
        """Batch generation error: record ERROR verdicts."""
        await self.handle(event_from_payload(EventKind.BATCH_ERROR, payload))


# ── Audit trail ─────────────────────────────────────────────────────────────


class AuditTrailPlugin(
    AuditTrail,
    MelleaRegistration,
    Plugin,
    name="mellea_skills_compiler-audit-trail",
    priority=100,
):
    """Audit trail wired to Mellea hooks.

    Priority 100 runs after all transform/sequential hooks, so Guardian
    verdicts (priority 40) are already recorded when entries are written.
    """

    async def _log(self, kind: EventKind, payload: Any) -> None:
        await self.handle(event_from_payload(kind, payload))

    @hook(HookType.GENERATION_PRE_CALL, mode=PluginMode.FIRE_AND_FORGET)
    async def log_pre_call(self, payload: Any, ctx: Any) -> None:
        """Log the prompt being sent to the LLM."""
        await self._log(EventKind.GENERATION_PRE, payload)

    @hook(HookType.GENERATION_POST_CALL, mode=PluginMode.FIRE_AND_FORGET)
    async def log_post_call(self, payload: Any, ctx: Any) -> None:
        """Log LLM output and any Guardian verdicts."""
        await self._log(EventKind.GENERATION_POST, payload)

    @hook(HookType.COMPONENT_PRE_EXECUTE, mode=PluginMode.FIRE_AND_FORGET)
    async def log_component_start(self, payload: Any, ctx: Any) -> None:
        await self._log(EventKind.COMPONENT_PRE, payload)

    @hook(HookType.COMPONENT_POST_SUCCESS, mode=PluginMode.FIRE_AND_FORGET)
    async def log_component_success(self, payload: Any, ctx: Any) -> None:
        await self._log(EventKind.COMPONENT_POST_OK, payload)

    @hook(HookType.COMPONENT_POST_ERROR, mode=PluginMode.FIRE_AND_FORGET)
    async def log_component_error(self, payload: Any, ctx: Any) -> None:
        await self._log(EventKind.COMPONENT_POST_ERROR, payload)

    @hook(HookType.VALIDATION_POST_CHECK, mode=PluginMode.FIRE_AND_FORGET)
    async def log_validation(self, payload: Any, ctx: Any) -> None:
        await self._log(EventKind.VALIDATION, payload)

    @hook(HookType.TOOL_PRE_INVOKE, mode=PluginMode.FIRE_AND_FORGET)
    async def log_tool_pre(self, payload: Any, ctx: Any) -> None:
        """Log tool call before execution."""
        await self._log(EventKind.TOOL_PRE, payload)

    @hook(HookType.TOOL_POST_INVOKE, mode=PluginMode.FIRE_AND_FORGET)
    async def log_tool_post(self, payload: Any, ctx: Any) -> None:
        """Log tool result after execution."""
        await self._log(EventKind.TOOL_POST, payload)

    @hook(HookType.GENERATION_ERROR, mode=PluginMode.FIRE_AND_FORGET)
    async def log_generation_error(self, payload: Any, ctx: Any) -> None:
        """Log a failed generation (mellea 0.7, #1307)."""
        await self._log(EventKind.GENERATION_ERROR, payload)

    @hook(HookType.GENERATION_BATCH_PRE_CALL, mode=PluginMode.FIRE_AND_FORGET)
    async def log_batch_pre_call(self, payload: Any, ctx: Any) -> None:
        """Log a batch generation about to fire."""
        await self._log(EventKind.BATCH_PRE, payload)

    @hook(HookType.GENERATION_BATCH_POST_CALL, mode=PluginMode.FIRE_AND_FORGET)
    async def log_batch_post_call(self, payload: Any, ctx: Any) -> None:
        """Log each item of a batch generation with its Guardian verdicts."""
        await self._log(EventKind.BATCH_POST, payload)

    @hook(HookType.GENERATION_BATCH_ERROR, mode=PluginMode.FIRE_AND_FORGET)
    async def log_batch_error(self, payload: Any, ctx: Any) -> None:
        """Log a batch generation error."""
        await self._log(EventKind.BATCH_ERROR, payload)

    # STREAMING_* hooks intentionally not subscribed. The compiler does not
    # currently emit streaming pipelines.
