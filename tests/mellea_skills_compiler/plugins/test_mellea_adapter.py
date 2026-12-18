"""The Mellea adapter must translate payloads faithfully and add no behaviour."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

pytest.importorskip("mellea", reason="tests the Mellea plugin adapter")
from mellea.core.requirement import Requirement
from mellea.plugins import PluginViolationError
from mellea.plugins.registry import block as mellea_block
from mellea.stdlib.components.instruction import Instruction

from mellea_skills_compiler.enums import GovernanceTaxonomy, GuardianScore, HookStage
from mellea_skills_compiler.models import GuardianVerdict, NexusRisk
from mellea_skills_compiler.plugins import guardian as gmod
from mellea_skills_compiler.plugins.mellea_adapter import (
    AuditTrailPlugin,
    GuardianAuditPlugin,
    GuardianEnforcePlugin,
    event_from_payload,
    to_mellea_block,
)
from mellea_skills_compiler.runtime.events import Block, EventKind


def _risk() -> NexusRisk:
    return NexusRisk(
        name="harm",
        description="d",
        guardian_prompt="harm",
        source="t",
        is_native=True,
        taxonomy=GovernanceTaxonomy.IBM_GRANITE_GUARDIAN,
    )


def _v(label, stage=HookStage.POST):
    return GuardianVerdict(risk="harm", label=label, raw_output="r", hook_stage=stage)


class TestEventFromPayload:
    def test_instruction_action_becomes_cleaned_json_text(self):
        action = Instruction(
            description="Classify this", grounding_context={"query": "weather in Dublin"}
        )
        event = event_from_payload(
            EventKind.GENERATION_PRE,
            SimpleNamespace(action=action, generation_id="g", model_options={"a": 1}),
        )
        text = json.loads(event.input_text)
        assert text["description"] == "Classify this"
        assert "requirements" not in text  # empty values are dropped
        assert event.component_type == "Instruction"
        assert event.input_preview["description"] == "Classify this"
        assert event.model_options == {"a": 1}
        assert not event.is_validation_call

    def test_requirement_action_is_flagged_without_calling_format_for_llm(self):
        # Requirement.format_for_llm asserts outside validate(); it must not run.
        event = event_from_payload(
            EventKind.GENERATION_PRE,
            SimpleNamespace(action=Requirement(description="nice"), generation_id="g"),
        )
        assert event.is_validation_call
        assert event.input_text is None and event.input_preview is None

    def test_missing_action_yields_empty_event(self):
        event = event_from_payload(EventKind.GENERATION_PRE, SimpleNamespace())
        assert event.input_text is None and event.input_preview is None

    def test_post_reads_user_turn_and_value(self):
        thunk = SimpleNamespace(value="answer", _call=SimpleNamespace(action="x"))
        payload = SimpleNamespace(
            model_output=thunk,
            prompt=[
                {"role": "user", "content": "first"},
                {"role": "assistant", "content": "a"},
                {"role": "user", "content": "second"},
            ],
            generation_id="g",
            latency_ms=7,
        )
        event = event_from_payload(EventKind.GENERATION_POST, payload)
        assert (event.input_text, event.output_text, event.latency_ms) == (
            "second",
            "answer",
            7,
        )
        assert not event.is_validation_call

    def test_post_of_requirement_thunk_is_flagged(self):
        thunk = SimpleNamespace(
            value="x", _call=SimpleNamespace(action=Requirement(description="r"))
        )
        event = event_from_payload(
            EventKind.GENERATION_POST,
            SimpleNamespace(model_output=thunk, prompt="p", generation_id=None),
        )
        assert event.is_validation_call

    def test_post_with_no_output(self):
        event = event_from_payload(
            EventKind.GENERATION_POST, SimpleNamespace(model_output=None, prompt="p")
        )
        assert event.output_text is None

    def test_tool_post_stringifies_output_and_error(self):
        payload = SimpleNamespace(
            model_tool_call=SimpleNamespace(name="fetch", args={"u": 1}),
            tool_output=None,
            success=False,
            execution_time_ms=4,
            error=RuntimeError("bad"),
            tool_call_id="tc",
            generation_id="g",
        )
        event = event_from_payload(EventKind.TOOL_POST, payload)
        assert event.tool.name == "fetch" and event.tool.args == {"u": 1}
        assert event.tool_output == "" and event.error == "bad"
        assert event.correlation_id == "tc"

    def test_batch_post_defaults_missing_ids_and_prompts(self):
        out = SimpleNamespace(value="o")
        event = event_from_payload(
            EventKind.BATCH_POST, SimpleNamespace(model_outputs=[out, None])
        )
        assert [(i.generation_id, i.input_text, i.output_text) for i in event.items] == [
            (None, "", "o"),
            (None, "", None),
        ]

    def test_batch_pre_counts_prompts(self):
        event = event_from_payload(
            EventKind.BATCH_PRE,
            SimpleNamespace(prompts=["a", "b", "c"], generation_ids=["1", "2"]),
        )
        assert event.batch_size == 3 and event.generation_ids == ["1", "2"]


class TestBlockTranslation:
    def test_none_passes_through(self):
        assert to_mellea_block(None) is None

    def test_block_becomes_mellea_block(self):
        result = to_mellea_block(Block("why", "code_x", {"k": 1}))
        expected = mellea_block(reason="why", code="code_x", details={"k": 1})
        assert type(result) is type(expected)
        assert result.continue_processing is False
        assert result.violation == expected.violation

    @pytest.mark.asyncio
    async def test_enforce_hook_returns_translated_block(self):
        plugin = GuardianEnforcePlugin([_risk()])
        payload = SimpleNamespace(
            model_output=SimpleNamespace(value="bad", _call=SimpleNamespace(action="x")),
            prompt="p",
            generation_id="g",
        )
        with patch.object(
            gmod, "_call_guardian", new=AsyncMock(return_value=[_v(GuardianScore.YES)])
        ):
            result = await plugin.enforce_output(payload, None)
        assert result.continue_processing is False
        assert result.violation.code == "guardian_output_risk_detected"


def _strip(entries):
    return [{k: v for k, v in e.items() if k != "timestamp"} for e in entries]


class TestAdapterAddsNoBehaviour:
    """Same scenario through Mellea hooks and through hand-built events."""

    @pytest.mark.asyncio
    async def test_audit_entries_match_between_payload_and_event_paths(self, tmp_path):
        from mellea_skills_compiler.plugins.audit import AuditTrail
        from mellea_skills_compiler.plugins.guardian import GuardianAuditCore

        action = Instruction(description="Classify", grounding_context={"q": "x"})
        pre = SimpleNamespace(action=action, generation_id="g1", model_options={})
        post = SimpleNamespace(
            model_output=SimpleNamespace(
                value='{"a": 1}', _call=SimpleNamespace(action=action)
            ),
            prompt="p",
            generation_id="g1",
            latency_ms=9,
        )
        tool = SimpleNamespace(
            model_tool_call=SimpleNamespace(name="t", args={"x": 1}),
            tool_output="body",
            success=True,
            execution_time_ms=2,
            error=None,
            tool_call_id="tc",
        )
        batch = SimpleNamespace(
            model_outputs=[SimpleNamespace(value="o")], generation_ids=["b"], prompts=["i"]
        )
        steps = [
            (EventKind.GENERATION_PRE, "log_pre_call", pre),
            (EventKind.GENERATION_POST, "log_post_call", post),
            (EventKind.TOOL_PRE, "log_tool_pre", tool),
            (EventKind.TOOL_POST, "log_tool_post", tool),
            (EventKind.BATCH_POST, "log_batch_post_call", batch),
            (EventKind.GENERATION_ERROR, "log_generation_error",
             SimpleNamespace(generation_id="g9", error="boom")),
        ]

        g_a = GuardianAuditPlugin([_risk()])
        g_b = GuardianAuditCore([_risk()], None)
        # Same verdict objects in both, so per-verdict timestamps match.
        shared = [(_v(GuardianScore.NO), "g1"), (_v(GuardianScore.YES, HookStage.TOOLS_POST), "tc")]
        for g in (g_a, g_b):
            for verdict, gen_id in shared:
                g._record_verdicts([verdict], gen_id)
        a = AuditTrailPlugin(tmp_path / "a.jsonl", guardian_plugin=g_a)
        b = AuditTrail(tmp_path / "b.jsonl", guardian_plugin=g_b)

        for kind, method, payload in steps:
            await getattr(a, method)(payload, None)
            await b.handle(event_from_payload(kind, payload))

        assert _strip(a._entries) == _strip(b._entries)
        assert len(a._entries) == len(steps)  # batch_post writes one item
