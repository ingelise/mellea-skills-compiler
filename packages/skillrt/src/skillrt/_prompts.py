"""Prompt construction. Templates are Mellea's, copied verbatim (see templates/NOTICE)."""

from __future__ import annotations

import copy
import inspect
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import jinja2

_TEMPLATES = Path(__file__).parent / "templates"
_ENV = jinja2.Environment(
    loader=jinja2.FileSystemLoader(str(_TEMPLATES)),
    autoescape=jinja2.select_autoescape(),
)


def _simplify(model_id: str) -> str:
    return re.sub(r"[-\.\/:,]", "", model_id.lower())


def instruction_template_name(model_id: str) -> str:
    """Mellea picks the ``granite`` template dir when its name is in the model id."""
    return (
        "Instruction.granite.jinja2"
        if "granite" in _simplify(model_id)
        else "Instruction.default.jinja2"
    )


def render_jinja_string(variables: Dict[str, str], s: str) -> str:
    return jinja2.Template(s).render(variables)


@dataclass
class Instruction:
    """A prompt made of a description, requirements, grounding context and examples."""

    description: Optional[str]
    requirements: List[Any] = field(default_factory=list)  # List[Requirement]
    icl_examples: List[str] = field(default_factory=list)
    grounding_context: Dict[str, str] = field(default_factory=dict)
    prefix: Optional[str] = None
    output_prefix: Optional[str] = None
    repair: Optional[str] = None

    component_type = "Instruction"

    def args(self) -> Dict[str, Any]:
        """Template arguments. Key order matches Mellea's ``format_for_llm().args``."""
        return {
            "prefix": self.prefix,
            "description": str(self.description),
            "requirements": [
                r.description
                for r in self.requirements
                if r.description is not None
                and r.description != ""
                and not r.check_only
            ],
            "icl_examples": [str(e) for e in self.icl_examples],
            "grounding_context": dict(self.grounding_context),
            "output_prefix": self.output_prefix,
            "repair": self.repair,
        }

    def render(self, model_id: str) -> str:
        return _ENV.get_template(instruction_template_name(model_id)).render(
            **self.args()
        )

    def preview(self) -> Dict[str, Any]:
        return self.args()

    def copy_and_repair(self, repair_string: str) -> "Instruction":
        res = copy.deepcopy(self)
        res.repair = repair_string
        return res


def resolve_signature(func: Callable) -> inspect.Signature:
    try:
        return inspect.signature(func, eval_str=True)
    except Exception:  # noqa: BLE001 - unresolvable annotations stay as strings
        return inspect.signature(func)


@dataclass
class GenerativeCall:
    """A call of an ``@generative`` function with its bound arguments."""

    function: Dict[str, Any]
    arguments_text: Optional[str]
    requirements: List[Any] = field(default_factory=list)

    component_type = "SyncGenerativeStub"

    def args(self) -> Dict[str, Any]:
        return {
            "function": self.function,
            "arguments": self.arguments_text,
            "requirements": [
                r.description
                for r in self.requirements
                if r.description is not None
                and r.description != ""
                and not r.check_only
            ],
        }

    def render(self, model_id: str) -> str:
        return _ENV.get_template("GenerativeStub.jinja2").render(**self.args())

    def preview(self) -> Dict[str, Any]:
        return self.args()

    def copy_and_repair(self, repair_string: str) -> "GenerativeCall":
        # Mellea's repair strategies only rewrite ``Instruction`` actions.
        return self


def render_judge(output: str, description: Optional[str]) -> str:
    return _ENV.get_template("Requirement.jinja2").render(
        output=output, description=description
    )
