"""Contract tests for the runtime-neutral event layer.

The neutral cores (``guardian``, ``audit``, ``runtime.events``) must work
without ``mellea``. The Mellea adapter must produce the same behaviour as
driving the cores with hand-built events.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from mellea_skills_compiler.enums import GovernanceTaxonomy, GuardianScore, HookStage
from mellea_skills_compiler.models import GuardianVerdict, NexusRisk
from mellea_skills_compiler.plugins import guardian as gmod
from mellea_skills_compiler.plugins.audit import AuditTrail
from mellea_skills_compiler.plugins.guardian import (
    GuardianAuditCore,
    GuardianEnforceCore,
)
from mellea_skills_compiler.runtime.events import (
    BatchItem,
    EventKind,
    LLMEvent,
    ToolCall,
)


def _risk(name="harm") -> NexusRisk:
    return NexusRisk(
        name=name,
        description=f"{name} risk",
        guardian_prompt=name,
        source="test",
        is_native=True,
        taxonomy=GovernanceTaxonomy.IBM_GRANITE_GUARDIAN,
    )


def _verdict(label, stage=HookStage.POST, risk="harm") -> GuardianVerdict:
    return GuardianVerdict(
        risk=risk, label=label, raw_output="raw", hook_stage=stage
    )


def _patch_guardian(verdicts):
    return patch.object(gmod, "_call_guardian", new=AsyncMock(return_value=verdicts))


# ── Neutral modules need no mellea ──────────────────────────────────────────


def test_neutral_modules_import_without_mellea():
    script = """
import sys, importlib.abc
class Blocker(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name == "mellea" or name.startswith("mellea."):
            raise ImportError("blocked " + name)
sys.meta_path.insert(0, Blocker())
import mellea_skills_compiler.runtime.events
import mellea_skills_compiler.plugins.guardian
import mellea_skills_compiler.plugins.audit
assert not any(m == "mellea" or m.startswith("mellea.") for m in sys.modules)
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", script], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


# ── Guardian core ───────────────────────────────────────────────────────────


class TestGuardianCoreAudit:
    @pytest.mark.asyncio
    async def test_generation_pre_records_verdicts_by_id(self):
        plugin = GuardianAuditCore([_risk()], None)
        v = _verdict(GuardianScore.YES, HookStage.PRE)
        with _patch_guardian([v]):
            result = await plugin.handle(
                LLMEvent(EventKind.GENERATION_PRE, generation_id="g1", input_text="hi")
            )
        assert result is None  # audit never blocks
        assert plugin.verdicts_by_generation_id["g1"] == [v]

    @pytest.mark.asyncio
    async def test_validation_call_is_skipped_pre_and_post(self):
        plugin = GuardianAuditCore([_risk()], None)
        mock = AsyncMock(return_value=[_verdict(GuardianScore.NO)])
        with patch.object(gmod, "_call_guardian", new=mock):
            await plugin.handle(
                LLMEvent(
                    EventKind.GENERATION_PRE, generation_id="g2", is_validation_call=True
                )
            )
            assert "g2" in plugin._requirement_generation_ids
            await plugin.handle(
                LLMEvent(
                    EventKind.GENERATION_POST,
                    generation_id="g2",
                    input_text="q",
                    output_text="a",
                )
            )
        mock.assert_not_called()
        assert plugin._requirement_generation_ids == set()
        assert plugin.all_verdicts == []

    @pytest.mark.asyncio
    async def test_validation_flag_skips_post_without_a_pre_event(self):
        plugin = GuardianAuditCore([_risk()], None)
        mock = AsyncMock(return_value=[])
        with patch.object(gmod, "_call_guardian", new=mock):
            await plugin.handle(
                LLMEvent(
                    EventKind.GENERATION_POST, output_text="a", is_validation_call=True
                )
            )
        mock.assert_not_called()

    @pytest.mark.asyncio
    async def test_empty_output_is_not_judged(self):
        plugin = GuardianAuditCore([_risk()], None)
        mock = AsyncMock(return_value=[])
        with patch.object(gmod, "_call_guardian", new=mock):
            await plugin.handle(LLMEvent(EventKind.GENERATION_POST, output_text=""))
        mock.assert_not_called()

    @pytest.mark.asyncio
    async def test_generation_error_records_one_error_verdict_per_risk(self):
        plugin = GuardianAuditCore([_risk("a"), _risk("b")], None)
        await plugin.handle(
            LLMEvent(EventKind.GENERATION_ERROR, generation_id="e1", error="boom")
        )
        assert [v.label for v in plugin.verdicts_by_generation_id["e1"]] == [
            GuardianScore.ERROR
        ] * 2

    @pytest.mark.asyncio
    async def test_batch_post_skips_empty_items_and_never_blocks(self):
        plugin = GuardianAuditCore([_risk()], None)
        v = _verdict(GuardianScore.YES)
        mock = AsyncMock(return_value=[v])
        items = [
            BatchItem("b1", "in", "out"),
            BatchItem("b2", "in", None),
            BatchItem("b3", "in", ""),
        ]
        with patch.object(gmod, "_call_guardian", new=mock):
            result = await plugin.handle(LLMEvent(EventKind.BATCH_POST, items=items))
        assert result is None
        assert mock.await_count == 1
        assert list(plugin.verdicts_by_generation_id) == ["b1"]

    @pytest.mark.asyncio
    async def test_batch_error_without_ids_still_records(self):
        plugin = GuardianAuditCore([_risk()], None)
        await plugin.handle(LLMEvent(EventKind.BATCH_ERROR, error="x"))
        assert len(plugin.all_verdicts) == 1

    @pytest.mark.asyncio
    async def test_tool_pre_is_observe_only_in_audit_mode(self):
        plugin = GuardianAuditCore([_risk()], None)
        mock = AsyncMock(return_value=[])
        with patch.object(gmod, "_call_guardian", new=mock):
            result = await plugin.handle(
                LLMEvent(EventKind.TOOL_PRE, tool=ToolCall("t", {"a": 1}))
            )
        assert result is None
        mock.assert_not_called()


class TestGuardianCoreEnforce:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "kind,label,code",
        [
            (EventKind.GENERATION_PRE, GuardianScore.YES, "guardian_input_risk_detected"),
            (EventKind.GENERATION_PRE, GuardianScore.ERROR, "guardian_input_risk_failure"),
            (EventKind.GENERATION_POST, GuardianScore.YES, "guardian_output_risk_detected"),
            (EventKind.GENERATION_POST, GuardianScore.FAILED, "guardian_output_risk_failure"),
            (EventKind.TOOL_PRE, GuardianScore.YES, "guardian_tool_input_risk_detected"),
            (EventKind.TOOL_POST, GuardianScore.YES, "guardian_tool_output_risk_detected"),
            (EventKind.TOOL_POST, GuardianScore.ERROR, "guardian_tool_output_risk_failure"),
        ],
    )
    async def test_flagged_or_failed_returns_block(self, kind, label, code):
        plugin = GuardianEnforceCore([_risk()], None)
        event = LLMEvent(
            kind,
            generation_id="g",
            input_text="in",
            output_text="out",
            tool=ToolCall("t", {}),
            tool_output="out",
            success=True,
        )
        with _patch_guardian([_verdict(label)]):
            result = await plugin.handle(event)
        assert result is not None and result.code == code

    @pytest.mark.asyncio
    async def test_clean_verdict_does_not_block(self):
        plugin = GuardianEnforceCore([_risk()], None)
        with _patch_guardian([_verdict(GuardianScore.NO)]):
            result = await plugin.handle(
                LLMEvent(EventKind.GENERATION_POST, input_text="i", output_text="o")
            )
        assert result is None

    @pytest.mark.asyncio
    async def test_failed_tool_call_is_not_judged(self):
        plugin = GuardianEnforceCore([_risk()], None)
        mock = AsyncMock(return_value=[_verdict(GuardianScore.YES)])
        with patch.object(gmod, "_call_guardian", new=mock):
            result = await plugin.handle(
                LLMEvent(
                    EventKind.TOOL_POST,
                    tool=ToolCall("t"),
                    tool_output="x",
                    success=False,
                )
            )
        assert result is None
        mock.assert_not_called()

    @pytest.mark.asyncio
    async def test_error_and_batch_events_never_block(self):
        plugin = GuardianEnforceCore([_risk()], None)
        for kind in (EventKind.GENERATION_ERROR, EventKind.BATCH_ERROR, EventKind.BATCH_PRE):
            assert await plugin.handle(LLMEvent(kind, error="e")) is None

    @pytest.mark.asyncio
    async def test_tool_events_correlate_on_tool_call_id_then_generation_id(self):
        plugin = GuardianEnforceCore([_risk()], None)
        v = _verdict(GuardianScore.NO, HookStage.TOOLS_POST, risk="tool:harm")
        with _patch_guardian([v]):
            await plugin.handle(
                LLMEvent(
                    EventKind.TOOL_POST,
                    tool_call_id="tc1",
                    generation_id="g1",
                    tool=ToolCall("t"),
                    tool_output="x",
                    success=True,
                )
            )
            await plugin.handle(
                LLMEvent(
                    EventKind.TOOL_POST,
                    generation_id="g2",
                    tool=ToolCall("t"),
                    tool_output="x",
                    success=True,
                )
            )
        assert set(plugin.verdicts_by_generation_id) == {"tc1", "g2"}


# ── Audit trail core ────────────────────────────────────────────────────────


def _trail(tmp_path: Path):
    guardian = GuardianAuditCore([_risk()], None)
    return guardian, AuditTrail(tmp_path / "audit.jsonl", guardian_plugin=guardian)


def _lines(path: Path):
    return [json.loads(l) for l in path.read_text().splitlines()]


class TestAuditTrailCore:
    @pytest.mark.asyncio
    async def test_generation_pre_without_input_preview_writes_nothing(self, tmp_path):
        _, trail = _trail(tmp_path)
        await trail.handle(LLMEvent(EventKind.GENERATION_PRE, generation_id="g"))
        assert not trail.log_path.exists()

    @pytest.mark.asyncio
    async def test_generation_events_carry_verdicts_by_id(self, tmp_path):
        guardian, trail = _trail(tmp_path)
        guardian._record_verdicts([_verdict(GuardianScore.YES)], "g1")
        await trail.handle(
            LLMEvent(
                EventKind.GENERATION_PRE,
                generation_id="g1",
                input_preview={"k": "v"},
                component_type="Instruction",
            )
        )
        await trail.handle(
            LLMEvent(
                EventKind.GENERATION_POST,
                generation_id="g1",
                output_text='{"a": 1}',
                latency_ms=5,
            )
        )
        pre, post = _lines(trail.log_path)
        assert pre["hook"] == "generation_pre_call"
        assert pre["input_preview"] == {"k": "v"}
        assert pre["risk_detected"] is True
        assert post["output_preview"] == {"a": 1}  # JSON output is parsed
        assert post["latency_ms"] == 5
        assert post["guardian_verdicts"][0]["label"] == GuardianScore.YES

    @pytest.mark.asyncio
    async def test_tool_post_falls_back_to_tool_prefixed_verdicts(self, tmp_path):
        guardian, trail = _trail(tmp_path)
        guardian._record_verdicts(
            [_verdict(GuardianScore.NO, HookStage.TOOLS_POST, risk="tool:harm")], None
        )
        await trail.handle(
            LLMEvent(
                EventKind.TOOL_POST,
                tool=ToolCall("fetch", {"u": 1}),
                tool_output="body",
                success=True,
                execution_time_ms=3,
                error="",
            )
        )
        (entry,) = _lines(trail.log_path)
        assert entry["tool_name"] == "fetch"
        assert entry["guardian_verdicts"][0]["risk"] == "tool:harm"
        assert entry["governance"] == "pattern3_llm_directed"

    @pytest.mark.asyncio
    async def test_batch_post_writes_one_entry_per_item(self, tmp_path):
        _, trail = _trail(tmp_path)
        await trail.handle(
            LLMEvent(
                EventKind.BATCH_POST,
                items=[BatchItem("a", "i", "o1"), BatchItem("b", "i", None)],
            )
        )
        entries = _lines(trail.log_path)
        assert [e["generation_id"] for e in entries] == ["a", "b"]
        assert entries[1]["output_preview"] == ""

    @pytest.mark.asyncio
    async def test_batch_pre_and_error_entries(self, tmp_path):
        _, trail = _trail(tmp_path)
        await trail.handle(
            LLMEvent(EventKind.BATCH_PRE, batch_size=2, generation_ids=["a", "b"])
        )
        await trail.handle(
            LLMEvent(EventKind.BATCH_ERROR, generation_ids=["a"], error="x")
        )
        pre, err = _lines(trail.log_path)
        assert pre["batch_size"] == 2 and pre["generation_ids"] == ["a", "b"]
        assert err["error"] == "x"
