"""Requirements: programmatic or LLM-judged checks on a generation."""

from __future__ import annotations

import re
from typing import Any, Callable, Optional

from skillrt._types import ModelOutputThunk, SimpleContext, ValidationResult

__all__ = [
    "Requirement",
    "ValidationResult",
    "check",
    "default_output_to_bool",
    "reqify",
    "req",
    "simple_validate",
]


def default_output_to_bool(x: Any) -> bool:
    """True for ``yes``/``y``, or when ``yes`` appears as a word (case-insensitive)."""
    output = str(x)
    if output.upper() in ("YES", "Y"):
        return True
    return "YES" in [w.upper() for w in re.split(r"\W+", output)]


class Requirement:
    """A condition the output must satisfy.

    With ``validation_fn`` it is checked in code. Without one the model judges
    it. ``check_only`` keeps the description out of the generation prompt but
    still validates it.
    """

    def __init__(
        self,
        description: Optional[str] = None,
        validation_fn: Optional[Callable[[SimpleContext], ValidationResult]] = None,
        *,
        output_to_bool: Optional[Callable[[Any], bool]] = default_output_to_bool,
        check_only: bool = False,
        chunking: Any = None,
    ):
        if chunking is not None:
            raise NotImplementedError("skillrt does not support streaming validation")
        self.description = description
        self.output_to_bool = output_to_bool
        self.validation_fn = validation_fn
        self.check_only = check_only

    def validate(
        self, judge: Callable[["Requirement", str], str], ctx: SimpleContext
    ) -> ValidationResult:
        """Validate ``ctx``'s last output. ``judge`` asks the model, returning its reply."""
        if self.validation_fn is not None:
            return self.validation_fn(ctx)

        assert self.output_to_bool is not None
        last = ctx.last_output()
        assert isinstance(last, ModelOutputThunk), "Context has no output to judge"
        reply = judge(self, last.value or "")
        # A bare yes/no is useless as repair guidance, so use the description.
        reason: Optional[str] = reply
        if reply and str(reply).strip().lower() in ("yes", "no"):
            reason = self.description
        try:
            return ValidationResult(self.output_to_bool(reply), reason=reason)
        except Exception as exc:  # noqa: BLE001 - fail closed, keep the error
            return ValidationResult(False, reason=None, error=exc)


def reqify(r: Any) -> Requirement:
    if type(r) is str:
        return Requirement(r)
    if isinstance(r, Requirement):
        return r
    raise Exception(f"reqify takes a str or requirement, not {r}")


def req(*args: Any, **kwargs: Any) -> Requirement:
    return Requirement(*args, **kwargs)


def check(*args: Any, **kwargs: Any) -> Requirement:
    return Requirement(*args, **kwargs, check_only=True)


def simple_validate(
    fn: Callable[[str], Any], *, reason: Optional[str] = None
) -> Callable[[SimpleContext], ValidationResult]:
    """Wrap ``fn(output) -> bool | (bool, str)`` as a ``validation_fn``."""

    def validate(ctx: SimpleContext) -> ValidationResult:
        out = ctx.last_output()
        if out is None or out.value is None:
            return ValidationResult(False)
        result = fn(out.value)
        if isinstance(result, tuple) and [type(x) for x in result] == [bool, str]:
            return ValidationResult(result[0], reason=result[1])
        if type(result) is bool:
            return ValidationResult(result, reason=reason)
        raise ValueError(
            f"function {getattr(fn, '__name__', fn)} passed to simple_validate "
            f"didn't return either bool or [bool, str]; returned {type(result)} instead"
        )

    return validate
