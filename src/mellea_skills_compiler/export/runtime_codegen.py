"""Retarget the generated export adapters from Mellea to skillrt.

The four export targets render one set of templates, and those templates wire Guardian
and the audit trail through Mellea's plugin manager. Rather than copy each template per
runtime, this module rewrites the few Mellea-specific statements after rendering. Every
rewrite must match, so a template change that breaks one fails loudly here instead of
silently shipping Mellea code in a skillrt bundle.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from mellea_skills_compiler.constants import MELLEA_PIN, SKILLRT_PIN

if TYPE_CHECKING:
    from mellea_skills_compiler.export.exporter import TranslationPlan

_GUARDIAN_IMPORT = (
    "from mellea_skills_compiler.plugins.guardian import GuardianPlugin, GuardianPluginFactory\n"
)
_AUDIT_IMPORT = "from mellea_skills_compiler.plugins.audit import AuditTrailPlugin\n"
_START_RE = re.compile(
    r"^(?P<i> +)import asyncio\n"
    r"(?P=i)from mellea\.plugins\.manager import initialize_plugins\n"
    r"\n"
    r"(?P=i)asyncio\.run\(initialize_plugins\(timeout=30\)\)[^\n]*\n",
    re.M,
)
_AUDIT_RE = re.compile(
    r"(?:(?P<target>\w+): AuditTrailPlugin = )?"
    r"AuditTrailPlugin\(log_path=(?P<path>[^\n]+?), guardian_plugin=guardian_plugin\)"
)


class RetargetError(RuntimeError):
    """A generated file no longer matches the template shape this module rewrites."""


def _retarget_python(name: str, code: str) -> str:
    if "GuardianPluginFactory" not in code:
        return code  # no Guardian wiring in this file

    def require(found: bool, what: str) -> None:
        if not found:
            raise RetargetError(
                f"{name}: could not find {what}; update export/runtime_codegen.py "
                f"to match the export template"
            )

    require(_GUARDIAN_IMPORT in code, "the Guardian import")
    code = code.replace(
        _GUARDIAN_IMPORT,
        "from mellea_skills_compiler.plugins.guardian import GuardianPlugin\n"
        "from mellea_skills_compiler.plugins.runtimes import get_runtime\n"
        "from mellea_skills_compiler.enums import Runtime\n"
        "_runtime = get_runtime(Runtime.SKILLRT)\n",
    )
    require("GuardianPluginFactory.create(" in code, "GuardianPluginFactory.create(...)")
    code = code.replace("GuardianPluginFactory.create(", "_runtime.create_guardian(")

    code, n = _START_RE.subn(lambda m: f"{m['i']}_runtime.start()\n", code)
    require(n == 1, "the plugin-manager start-up block")

    code = code.replace(_AUDIT_IMPORT, "")
    code, n = _AUDIT_RE.subn(
        lambda m: (f"{m['target']} = " if m["target"] else "")
        + f"_runtime.create_audit({m['path']}, guardian_plugin)",
        code,
    )
    require(n == 1, "the AuditTrailPlugin construction")
    require("mellea.plugins" not in code, "no remaining Mellea plugin reference")
    return code


def retarget_plan(plan: "TranslationPlan", runtime: str) -> "TranslationPlan":
    """Rewrite ``plan`` in place for ``runtime``; a no-op for Mellea."""
    plan.runtime = runtime
    if runtime != "skillrt":
        return plan
    for adapter_file in plan.adapter_files:
        path = adapter_file.relative_path
        if path.endswith((".py", ".sh")):
            adapter_file.content = _retarget_python(path, adapter_file.content)
        if path.endswith("pyproject.toml") and MELLEA_PIN in adapter_file.content:
            adapter_file.content = adapter_file.content.replace(MELLEA_PIN, SKILLRT_PIN)
    return plan
