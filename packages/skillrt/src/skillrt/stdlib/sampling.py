"""Sampling strategies: how many attempts, and how to repair between them."""

from __future__ import annotations

from typing import Any, List, Optional, Sequence, Tuple

from skillrt._prompts import Instruction
from skillrt._types import ValidationResult

__all__ = ["RejectionSamplingStrategy", "RepairTemplateStrategy"]

Failure = Tuple[Any, ValidationResult]  # (Requirement, result)


class RejectionSamplingStrategy:
    """Retry the same call until every requirement passes or the budget runs out.

    ``loop_budget`` is the total number of generate+validate attempts.
    """

    def __init__(
        self,
        *,
        loop_budget: int = 1,
        concurrency_budget: int = 1,
        requirements: Optional[List[Any]] = None,
    ):
        if loop_budget < 1:
            raise ValueError("Loop budget must be at least 1.")
        if concurrency_budget != 1:
            raise NotImplementedError("skillrt does not support concurrency_budget > 1")
        self.loop_budget = loop_budget
        self.requirements = requirements

    @staticmethod
    def select_from_failure(attempts: Sequence[Any]) -> int:
        """Index of the attempt to return when the budget is exhausted."""
        return 0

    @staticmethod
    def repair(action: Any, failed: List[Failure]) -> Any:
        return action


class RepairTemplateStrategy(RejectionSamplingStrategy):
    """Rejection sampling that tells the model which requirements failed."""

    @staticmethod
    def repair(action: Any, failed: List[Failure]) -> Any:
        if not isinstance(action, Instruction):
            return action
        lines = [
            f"* {validation.reason}" if validation.reason else f"* {req.description}"
            for req, validation in failed
        ]
        text = "The following requirements failed before:\n" + "\n".join(lines)
        return action.copy_and_repair(text)
