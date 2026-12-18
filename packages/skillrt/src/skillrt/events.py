"""Target-neutral LLM-call event contract (source of truth).

Lives in ``skillrt`` so the runtime can emit events without depending on the
compiler. ``mellea_skills_compiler.runtime.events`` re-exports it.

Guardian and the audit trail consume :class:`LLMEvent`. A runtime adapter
produces one event per observable step and, in enforce mode, honours the
:class:`Block` that a handler returns.

Design notes
------------
* Events carry already-extracted text (``input_text``, ``output_text``).
  Pulling text out of a runtime's own prompt objects is the adapter's job,
  so core logic never needs to know what a runtime's component types are.
* ``is_validation_call`` marks generations made to judge a requirement.
  Guardian skips them, because they are not user-facing output.
* ``generation_id`` is the correlation key between a PRE and a POST event.
  A runtime that cannot supply one leaves it ``None``. Consumers then fall
  back to positional lookup, as they do today on old Mellea versions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class EventKind(str, Enum):
    """Observable steps. Values equal the audit trail's ``hook`` field."""

    GENERATION_PRE = "generation_pre_call"
    GENERATION_POST = "generation_post_call"
    GENERATION_ERROR = "generation_error"
    BATCH_PRE = "generation_batch_pre_call"
    BATCH_POST = "generation_batch_post_call"
    BATCH_ERROR = "generation_batch_error"
    TOOL_PRE = "tool_pre_invoke"
    TOOL_POST = "tool_post_invoke"
    COMPONENT_PRE = "component_pre_execute"
    COMPONENT_POST_OK = "component_post_success"
    COMPONENT_POST_ERROR = "component_post_error"
    VALIDATION = "validation_post_check"


@dataclass(frozen=True)
class ToolCall:
    name: str = "unknown"
    args: Any = field(default_factory=dict)


@dataclass(frozen=True)
class BatchItem:
    """One element of a batched generation."""

    generation_id: Optional[str] = None
    input_text: str = ""
    output_text: Optional[str] = None


@dataclass(frozen=True)
class LLMEvent:
    """One observable step of an LLM pipeline. Unused fields stay ``None``."""

    kind: EventKind
    generation_id: Optional[str] = None
    # Correlates TOOL_PRE and TOOL_POST. Falls back to generation_id.
    tool_call_id: Optional[str] = None
    session_id: str = ""
    request_id: str = ""

    # Generation events
    input_text: Optional[str] = None
    # Structured prompt arguments, kept for the audit trail's input_preview.
    input_preview: Optional[Dict[str, Any]] = None
    output_text: Optional[str] = None
    is_validation_call: bool = False
    component_type: str = ""
    model_options: Dict[str, Any] = field(default_factory=dict)
    latency_ms: Any = 0

    # Tool events
    tool: Optional[ToolCall] = None
    tool_output: Optional[str] = None
    success: Optional[bool] = None
    execution_time_ms: Any = None

    # Error, batch and validation events
    error: Optional[str] = None
    # BATCH_POST carries one item per generation. BATCH_PRE and BATCH_ERROR
    # carry ``generation_ids`` (and ``batch_size`` for BATCH_PRE) instead.
    items: List[BatchItem] = field(default_factory=list)
    generation_ids: List[Optional[str]] = field(default_factory=list)
    batch_size: int = 0
    passed: Optional[bool] = None
    reason: str = ""

    @property
    def correlation_id(self) -> Optional[str]:
        """Id under which verdicts for this event are indexed."""
        if self.kind in (EventKind.TOOL_PRE, EventKind.TOOL_POST):
            return self.tool_call_id or self.generation_id
        return self.generation_id


@dataclass(frozen=True)
class Block:
    """A handler's request to halt the pipeline (enforce mode).

    Adapters translate this to the runtime's own mechanism. The Mellea
    adapter returns ``mellea.plugins.registry.block(...)``, which surfaces as
    ``PluginViolationError``. Another runtime should raise an equivalent.
    """

    reason: str
    code: str
    details: Dict[str, Any] = field(default_factory=dict)
