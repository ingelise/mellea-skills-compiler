"""Runtime-neutral contracts shared by every LLM runtime the compiler targets.

Nothing under this package may import ``mellea``. Runtime adapters (see
``mellea_skills_compiler.plugins.mellea_adapter``) translate their own hook
payloads into :class:`LLMEvent` and translate :class:`Block` back into the
runtime's own blocking mechanism.
"""

from mellea_skills_compiler.runtime.events import (
    BatchItem,
    Block,
    EventKind,
    LLMEvent,
    ToolCall,
)

__all__ = ["BatchItem", "Block", "EventKind", "LLMEvent", "ToolCall"]
