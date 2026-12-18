"""What skillrt does not support, in one place.

The compiler reads this to warn the code-writing model (grounding file, runtime
directive) and to lint compiled packages, so the lists must match what the
runtime actually rejects. ``tests/skillrt/test_support_contract.py`` enforces that.
"""

from __future__ import annotations

# Mellea session methods that skillrt does not implement (calling them is an AttributeError).
UNSUPPORTED_SESSION_METHODS = (
    "query",
    "transform",
    "chat",
    "react",
    "validate",
    "avalidate",
    "ainstruct",
    "aact",
    "achat",
    "aquery",
    "atransform",
)

# ``m.instruct(...)`` keyword arguments that raise NotImplementedError when truthy.
UNSUPPORTED_INSTRUCT_KWARGS = ("return_sampling_results", "tool_calls", "images", "audio")

# ``@generative`` call keyword arguments that raise NotImplementedError when set.
UNSUPPORTED_GENERATIVE_KWARGS = ("precondition_requirements",)

