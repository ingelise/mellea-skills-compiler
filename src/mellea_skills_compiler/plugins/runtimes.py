"""Per-runtime wiring for ``run`` and ``certify``.

A runtime knows how to build the Guardian and audit plugins, how to start its
plugin system, and what a compiled package's ``import mellea`` should mean.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any, ContextManager, List

from mellea_skills_compiler.enums import GuardianMode, Runtime


class RuntimeNotInstalledError(ImportError):
    """The selected runtime's library is not installed."""


class _MelleaRuntime:
    name = Runtime.MELLEA

    def __init__(self) -> None:
        import importlib.util

        try:
            installed = importlib.util.find_spec("mellea") is not None
        except ImportError:
            installed = False
        if not installed:
            raise RuntimeNotInstalledError(
                "The mellea runtime needs the `mellea` package, which is not installed. "
                "Install it with `pip install 'mellea-skills-compiler[mellea]'`, or run the "
                "skill on the runtime that ships with this tool: `--runtime skillrt`."
            )

    def create_guardian(self, mode: GuardianMode, risks: List[Any], engine: Any):
        from mellea_skills_compiler.plugins.guardian import GuardianPluginFactory

        return GuardianPluginFactory.create(mode, risks, engine)

    def create_audit(self, log_path: Path, guardian: Any):
        from mellea_skills_compiler.plugins.mellea_adapter import AuditTrailPlugin

        return AuditTrailPlugin(log_path=log_path, guardian_plugin=guardian)

    def start(self) -> None:
        import asyncio

        from mellea.plugins.manager import initialize_plugins

        asyncio.run(initialize_plugins(timeout=30))

    def package_context(self) -> ContextManager[None]:
        return contextlib.nullcontext()


class _SkillrtRuntime:
    name = Runtime.SKILLRT

    def create_guardian(self, mode: GuardianMode, risks: List[Any], engine: Any):
        from mellea_skills_compiler.plugins import skillrt_adapter

        cls = (
            skillrt_adapter.SkillrtGuardianEnforce
            if mode == GuardianMode.ENFORCE
            else skillrt_adapter.SkillrtGuardianAudit
        )
        return cls(risks, engine)

    def create_audit(self, log_path: Path, guardian: Any):
        from mellea_skills_compiler.plugins.skillrt_adapter import SkillrtAuditTrail

        return SkillrtAuditTrail(log_path=log_path, guardian_plugin=guardian)

    def start(self) -> None:
        return None

    def package_context(self) -> ContextManager[None]:
        # Packages compiled before skillrt existed say ``import mellea``.
        from skillrt.compat import alias_as_mellea

        return alias_as_mellea()


def get_runtime(runtime: Runtime):
    if runtime == Runtime.SKILLRT:
        return _SkillrtRuntime()
    return _MelleaRuntime()
