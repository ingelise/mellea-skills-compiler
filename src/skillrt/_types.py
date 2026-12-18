"""Small value types shared by the runtime."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List, Optional


class ModelOutputThunk:
    """Result of a generation. ``value`` is the raw text (JSON when ``format`` was set)."""

    def __init__(self, value: Optional[str]):
        self.value = value

    def __str__(self) -> str:
        return self.value or ""

    def __repr__(self) -> str:
        return f"ModelOutputThunk({self.value!r})"


@dataclass
class ValidationResult:
    result: bool
    reason: Optional[str] = None
    error: Optional[BaseException] = None

    def as_bool(self) -> bool:
        return bool(self.result)

    def __bool__(self) -> bool:
        return self.as_bool()


@dataclass
class SimpleContext:
    """What a ``validation_fn`` sees: the output being validated."""

    outputs: List[ModelOutputThunk] = field(default_factory=list)

    def last_output(self) -> Optional[ModelOutputThunk]:
        return self.outputs[-1] if self.outputs else None
