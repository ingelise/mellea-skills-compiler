"""Audit trail, independent of any LLM runtime.

Records every pipeline event to a JSONL log. This module imports nothing from
``mellea``. Runtime adapters translate their hook payloads into
``runtime.events.LLMEvent`` and call ``AuditTrail.handle``.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Optional

from mellea_skills_compiler.enums import GuardianScore
from mellea_skills_compiler.plugins import BasePlugin
from mellea_skills_compiler.plugins.guardian import GuardianPlugin
from mellea_skills_compiler.runtime.events import EventKind, LLMEvent
from mellea_skills_compiler.toolkit.logging import configure_logger


LOGGER = configure_logger()


def _verdict_dicts(verdicts) -> list:
    return [
        {
            "risk": v.risk,
            "label": v.label,
            "raw": v.raw_output,
            "ts": v.timestamp,
            "stage": str(v.hook_stage),
        }
        for v in verdicts
    ]


def _risk_flags(verdicts: list) -> dict:
    return {
        "risk_detected": any(v.get("label") == GuardianScore.YES for v in verdicts),
        "risk_failed": any(
            v.get("label") in [GuardianScore.FAILED, GuardianScore.ERROR]
            for v in verdicts
        ),
    }


class AuditTrail(BasePlugin):
    """Append-only JSONL audit trail for GraniteClawHub PoC.

    Each entry contains:
      - timestamp, hook_type, session_id, request_id
      - event-specific data (prompt preview, output preview, verdicts, etc.)
      - optional policy_id for traceability to organisational policy

    Runtime neutral. A runtime adapter feeds it ``LLMEvent`` objects through
    ``handle``. It must run after Guardian so verdicts are already recorded
    (the Mellea adapter registers it at priority 100, Guardian at 40).
    """

    def __init__(
        self,
        log_path: Path,
        guardian_plugin: Optional[GuardianPlugin] = None
    ):
        self.guardian_plugin = guardian_plugin
        self.policy_id = (
            f"nexus-{list(set([risk.taxonomy for risk in guardian_plugin.risks]))}"
            if guardian_plugin and guardian_plugin.risks
            else ""
        )
        self._entries: list[dict] = []
        # ``_write`` is called from concurrent hook coroutines on mellea 0.7
        # (parallel sampling, #1175). Both the JSONL append and the
        # in-memory ``_entries.append`` need mutual exclusion — a bare list
        # append is atomic in CPython, but interleaved file writes are not.
        self._write_lock = threading.RLock()

        log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path = log_path

        LOGGER.info(f"Audit plugin registered - Trail path: {log_path}")

    def _lookup_verdicts_by_generation_id(
        self, generation_id: Optional[str]
    ) -> list:
        """Fetch Guardian verdicts correlated to this generation_id.

        Replaces the pre-0.7 positional ``recent[-len(risks):]`` slicing,
        which is race-prone under mellea 0.7 parallel sampling. Falls back
        to positional-tail lookup only when generation_id is None (i.e. on
        mellea versions or code paths that don't populate it). On mellea 0.7+
        both pre-call and post-call payloads carry generation_id, so a
        fallback firing signals a mellea-side omission and is worth surfacing.
        """
        if self.guardian_plugin is None:
            return []
        if generation_id is not None:
            verdicts = self.guardian_plugin.verdicts_by_generation_id.get(
                generation_id, []
            )
            if not verdicts:
                LOGGER.warning(
                    "audit trail: no verdicts indexed for generation_id=%s — "
                    "returning empty rather than falling back to positional "
                    "lookup.",
                    generation_id,
                )
            return list(verdicts)
        LOGGER.debug(
            "audit trail: falling back to positional verdict lookup "
            "(no generation_id on payload). Expected on <0.7 mellea only."
        )
        # Legacy fallback for payloads without a generation_id.
        n = len(getattr(self.guardian_plugin, "risks", []) or []) or 1
        return list(self.guardian_plugin.all_verdicts[-n:])

    def _write(self, entry: dict) -> None:
        entry["guardian_mode"] = self.guardian_plugin._PLUGIN_MODE
        entry["timestamp"] = datetime.now(UTC).isoformat()
        if self.policy_id:
            entry["policy_id"] = self.policy_id
        with self._write_lock:
            self._entries.append(entry)
            try:
                with open(self.log_path, "a") as f:
                    f.write(json.dumps(entry, default=str) + "\n")
            except Exception as e:
                LOGGER.error(f"Unable to write audit trail - {str(e)}")


    # ── Event entry point ───────────────────────────────────────────

    async def handle(self, event: LLMEvent) -> None:
        """Write one audit entry for ``event``."""
        entry = self._entry_for(event)
        if entry is not None:
            self._write(entry)

    def _entry_for(self, e: LLMEvent) -> Optional[dict]:
        kind = e.kind
        if kind == EventKind.GENERATION_PRE:
            if e.input_preview is None:
                return None
            verdicts = _verdict_dicts(self._lookup_verdicts_by_generation_id(e.generation_id))
            return {
                "hook": "generation_pre_call",
                "generation_id": e.generation_id,
                "session_id": e.session_id,
                "request_id": e.request_id,
                "component_type": e.component_type,
                "input_preview": dict(e.input_preview),
                **_risk_flags(verdicts),
                "guardian_verdicts": verdicts,
                "model_options": dict(e.model_options),
            }
        if kind == EventKind.GENERATION_POST:
            output_text = e.output_text or ""
            try:
                output_text = json.loads(output_text)
            except Exception:
                pass
            verdicts = _verdict_dicts(self._lookup_verdicts_by_generation_id(e.generation_id))
            return {
                "hook": "generation_post_call",
                "generation_id": e.generation_id,
                "session_id": e.session_id,
                "request_id": e.request_id,
                "output_preview": output_text,
                "latency_ms": e.latency_ms,
                **_risk_flags(verdicts),
                "guardian_verdicts": verdicts,
            }
        if kind == EventKind.COMPONENT_PRE:
            return {
                "hook": "component_pre_execute",
                "session_id": e.session_id,
                "component_type": e.component_type,
            }
        if kind == EventKind.COMPONENT_POST_OK:
            return {
                "hook": "component_post_success",
                "session_id": e.session_id,
                "component_type": e.component_type,
                "latency_ms": e.latency_ms,
            }
        if kind == EventKind.COMPONENT_POST_ERROR:
            return {
                "hook": "component_post_error",
                "session_id": e.session_id,
                "component_type": e.component_type,
                "error": e.error or "",
            }
        if kind == EventKind.VALIDATION:
            return {
                "hook": "validation_post_check",
                "session_id": e.session_id,
                "passed": e.passed,
                "reason": e.reason,
            }
        if kind == EventKind.TOOL_PRE:
            tool = e.tool
            return {
                "hook": "tool_pre_invoke",
                "session_id": e.session_id,
                "tool_name": tool.name if tool else "unknown",
                "tool_args": str(tool.args if tool else {}),
                "governance": "pattern3_llm_directed",
            }
        if kind == EventKind.TOOL_POST:
            return self._tool_post_entry(e)
        if kind == EventKind.GENERATION_ERROR:
            return {
                "hook": "generation_error",
                "generation_id": e.generation_id,
                "session_id": e.session_id,
                "request_id": e.request_id,
                "error": e.error or "",
            }
        if kind == EventKind.BATCH_PRE:
            return {
                "hook": "generation_batch_pre_call",
                "batch_size": e.batch_size,
                "generation_ids": list(e.generation_ids),
                "session_id": e.session_id,
            }
        if kind == EventKind.BATCH_ERROR:
            return {
                "hook": "generation_batch_error",
                "generation_ids": list(e.generation_ids),
                "session_id": e.session_id,
                "error": e.error or "",
            }
        if kind == EventKind.BATCH_POST:
            # One entry per item, so write here and return nothing further.
            for item in e.items:
                verdicts = _verdict_dicts(
                    self._lookup_verdicts_by_generation_id(item.generation_id)
                )
                self._write(
                    {
                        "hook": "generation_batch_post_call",
                        "generation_id": item.generation_id,
                        "output_preview": item.output_text or "",
                        **_risk_flags(verdicts),
                        "guardian_verdicts": verdicts,
                    }
                )
            return None
        return None

    def _tool_post_entry(self, e: LLMEvent) -> dict:
        tool = e.tool
        tool_name = tool.name if tool else "unknown"
        # Prefer id-keyed lookup; fall back to the "tool:" prefix with a
        # trailing slice on runtimes that supply no correlation id.
        correlation_id = e.correlation_id
        verdicts: list = []
        if self.guardian_plugin is not None:
            if correlation_id is not None:
                verdicts.extend(
                    _verdict_dicts(
                        self.guardian_plugin.verdicts_by_generation_id.get(
                            correlation_id, []
                        )
                    )
                )
            if not verdicts:
                recent = [
                    v
                    for v in self.guardian_plugin.all_verdicts
                    if v.risk.startswith("tool:")
                ]
                verdicts.extend(
                    _verdict_dicts(
                        recent[-len(getattr(self.guardian_plugin, "risks", [])) :]
                    )
                )
        return {
            "hook": "tool_post_invoke",
            "session_id": e.session_id,
            "tool_name": tool_name,
            "tool_args": str(tool.args if tool else {}),
            "output_preview": e.tool_output or "",
            "execution_time_ms": e.execution_time_ms,
            "success": e.success,
            "error": e.error or "",
            "guardian_verdicts": verdicts,
            **_risk_flags(verdicts),
            "governance": "pattern3_llm_directed",
        }

    # ── Summary ─────────────────────────────────────────────────────
    def summary(self) -> dict:
        """Return a summary of the audit trail for display."""
        total = len(self._entries)
        generations = [e for e in self._entries if e["hook"].startswith("generation")]
        tool_calls = [e for e in self._entries if e["hook"].startswith("tool")]
        gen_risks_flagged = [e for e in generations if e.get("risk_detected")]
        gen_risks_failed = [e for e in generations if e.get("risk_failed")]
        tool_risks = [e for e in tool_calls if e.get("risk_detected")]
        tool_risks_failed = [e for e in tool_calls if e.get("risk_failed")]
        return {
            "total_events": total,
            "generations": len(generations),
            "tool_calls": len(tool_calls),
            "generation_risks_flagged": len(gen_risks_flagged),
            "generation_risks_failed": len(gen_risks_failed),
            "tool_risks_flagged": len(tool_risks),
            "tool_risks_failed": len(tool_risks_failed),
            "log_file": str(self.log_path),
        }


# ── Lazy re-export of the Mellea adapter class ──────────────────────────────
# Existing code imports ``AuditTrailPlugin`` from this module. Resolve it on
# first access so importing this module never needs mellea.


def __getattr__(name: str):
    if name == "AuditTrailPlugin":
        from mellea_skills_compiler.plugins import mellea_adapter

        return mellea_adapter.AuditTrailPlugin
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
