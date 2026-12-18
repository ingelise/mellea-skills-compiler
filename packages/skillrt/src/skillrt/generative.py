"""``@generative``: turn a function's signature and docstring into an LLM call."""

from __future__ import annotations

import functools
import inspect
from typing import Any, Callable, Dict, Generic, List, Optional, TypeVar, get_type_hints

from pydantic import BaseModel, Field, create_model

from skillrt._prompts import GenerativeCall, resolve_signature
from skillrt.session import Session
from skillrt.stdlib.requirements import reqify

R = TypeVar("R")

# Parameter names that would collide with the call's own keywords.
DISALLOWED_PARAM_NAMES = [
    "f_args",
    "f_kwargs",
    "m",
    "context",
    "backend",
    "model_options",
    "strategy",
    "precondition_requirements",
    "requirements",
]


class FunctionResponse(BaseModel, Generic[R]):
    result: R = Field(description="The function result")


def _response_model(func: Callable[..., Any]) -> type[BaseModel]:
    try:
        return_type = get_type_hints(func).get("return", Any)
    except Exception:  # noqa: BLE001 - degrade to Any like Mellea
        return_type = Any
    name = f"{func.__name__.replace('_', ' ').title().replace(' ', '')}Response"
    return create_model(
        name,
        result=(return_type, Field(description=f"Result of {func.__name__}")),
        __base__=FunctionResponse[return_type],  # type: ignore[valid-type]
    )


def _format_argument(func: Callable[..., Any], key: str, val: Any) -> str:
    sig = resolve_signature(func)
    param = sig.parameters.get(key)
    if param and param.annotation is not inspect.Parameter.empty:
        param_type = param.annotation
    else:
        param_type = type(val)
    if param_type is str:
        val = f'"{val!s}"'
    return f"- {key}: {val}  (type: {param_type})"


class GenerativeSlot:
    def __init__(self, func: Callable[..., Any]):
        bad = [p for p in inspect.signature(func).parameters if p in DISALLOWED_PARAM_NAMES]
        if bad:
            raise ValueError(
                f"cannot create a generative stub with disallowed parameter names: {bad}"
            )
        self._func = func
        self._response_model = _response_model(func)
        functools.update_wrapper(self, func)

    def __call__(
        self,
        m: Session,
        *args: Any,
        requirements: Optional[List[Any]] = None,
        strategy: Any = None,
        model_options: Optional[Dict[str, Any]] = None,
        precondition_requirements: Optional[List[Any]] = None,
        **kwargs: Any,
    ) -> Any:
        if args:
            raise TypeError(
                "generative stubs take the original function's parameters as keyword arguments"
            )
        if precondition_requirements:
            raise NotImplementedError("skillrt does not support precondition_requirements")

        bound = inspect.signature(self._func).bind(**kwargs)
        bound.apply_defaults()
        arguments = dict(bound.arguments)
        arguments_text = (
            "\n".join(_format_argument(self._func, k, v) for k, v in arguments.items())
            if arguments
            else None
        )
        reqs = [reqify(r) for r in (requirements or [])]
        call = GenerativeCall(
            function={
                "name": self._func.__name__,
                "signature": str(resolve_signature(self._func)),
                "docstring": inspect.getdoc(self._func),
            },
            arguments_text=arguments_text,
            requirements=reqs,
        )
        if arguments:
            # Mellea validates argument preconditions first; with none, that is an empty round.
            m._emit_validation([])
        thunk = m.act(
            call,
            reqs if strategy is not None else None,
            strategy,
            self._response_model,
            model_options,
        )
        return self._response_model.model_validate_json(thunk.value).result


def generative(func: Callable[..., R]) -> GenerativeSlot:
    return GenerativeSlot(func)
