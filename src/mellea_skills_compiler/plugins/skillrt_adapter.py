"""Attach the runtime-neutral governance plugins to skillrt's hook bus.

skillrt already emits ``LLMEvent`` objects, so no payload conversion is
needed. The adapter only registers the cores and says whether each blocks.
"""

from __future__ import annotations

from typing import Any

from skillrt._hooks import get_bus

from mellea_skills_compiler.plugins.audit import AuditTrail
from mellea_skills_compiler.plugins.guardian import (
    GuardianAuditCore,
    GuardianEnforceCore,
)


class SkillrtRegistration:
    """Registers a core with the skillrt hook bus."""

    _SKILLRT_PRIORITY = 50
    _SKILLRT_BLOCKING = False
    _SKILLRT_NAME = "plugin"

    def register(self) -> None:
        get_bus().register(
            self,
            priority=self._SKILLRT_PRIORITY,
            blocking=self._SKILLRT_BLOCKING,
            name=self._SKILLRT_NAME,
        )

    def deregister(self) -> None:
        get_bus().unregister(self)


# Guardian runs before the audit trail, so verdicts exist when entries are written.


class SkillrtGuardianAudit(GuardianAuditCore, SkillrtRegistration):
    _SKILLRT_PRIORITY = 40
    _SKILLRT_NAME = "granite-guardian-audit"


class SkillrtGuardianEnforce(GuardianEnforceCore, SkillrtRegistration):
    _SKILLRT_PRIORITY = 40
    _SKILLRT_BLOCKING = True
    _SKILLRT_NAME = "granite-guardian-enforce"


class SkillrtAuditTrail(AuditTrail, SkillrtRegistration):
    _SKILLRT_PRIORITY = 100
    _SKILLRT_NAME = "mellea_skills_compiler-audit-trail"

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
