"""skillrt behaviour that Mellea parity does not cover: events, blocking, errors."""

from __future__ import annotations

import asyncio
from typing import Any, List, Optional

import pytest

from skillrt import generative, start_session
from skillrt._hooks import BlockedError, HookBus
from skillrt.events import Block, EventKind, LLMEvent
from skillrt.stdlib.requirements import req, simple_validate
from skillrt.stdlib.sampling import RejectionSamplingStrategy, RepairTemplateStrategy


class ScriptedTransport:
    def __init__(self, replies: List[str]):
        self.replies = list(replies)
        self.calls: List[dict] = []

    def chat(self, messages, *, model, schema, options) -> str:
        self.calls.append({"messages": messages, "schema": schema, "options": options})
        if isinstance(self.replies[0], Exception):
            raise self.replies.pop(0)
        return self.replies.pop(0)


class Recorder:
    def __init__(self, block_on: Optional[EventKind] = None):
        self.events: List[LLMEvent] = []
        self.block_on = block_on

    async def handle(self, event: LLMEvent) -> Optional[Block]:
        self.events.append(event)
        if event.kind == self.block_on:
            return Block("nope", "test_block", {"k": 1})
        return None

    def kinds(self) -> List[str]:
        return [e.kind.value for e in self.events]


def session(replies, bus=None, **kw):
    return start_session("ollama", "granite4.1:3B", transport=ScriptedTransport(replies), bus=bus or HookBus(), **kw)


class TestEvents:
    def test_instruct_emits_component_generation_and_validation_events(self):
        bus, rec = HookBus(), Recorder()
        bus.register(rec)
        r = req("short", validation_fn=simple_validate(lambda s: True))
        with session(["out"], bus) as m:
            m.instruct("Go.", requirements=[r], strategy=RejectionSamplingStrategy(loop_budget=1))
        assert rec.kinds() == [
            "component_pre_execute",
            "generation_pre_call",
            "generation_post_call",
            "validation_post_check",
            "component_post_success",
        ]

    def test_pre_and_post_share_a_generation_id_and_carry_text(self):
        bus, rec = HookBus(), Recorder()
        bus.register(rec)
        with session(["answer"], bus) as m:
            m.instruct("Go.", grounding_context={"k": "v"}, strategy=None)
        pre = next(e for e in rec.events if e.kind == EventKind.GENERATION_PRE)
        post = next(e for e in rec.events if e.kind == EventKind.GENERATION_POST)
        assert pre.generation_id and pre.generation_id == post.generation_id
        assert '"description": "Go."' in pre.input_text
        assert pre.component_type == "Instruction"
        assert pre.input_preview["grounding_context"] == {"k": "v"}
        assert (post.output_text, post.is_validation_call) == ("answer", False)
        assert post.input_text.endswith("Go.")

    def test_judge_generations_are_flagged_as_validation_calls(self):
        bus, rec = HookBus(), Recorder()
        bus.register(rec)
        with session(["out", "yes"], bus) as m:
            m.instruct("Go.", requirements=["be nice"], strategy=RejectionSamplingStrategy(loop_budget=1))
        flags = [(e.kind.value, e.is_validation_call) for e in rec.events if "generation" in e.kind.value]
        assert flags == [
            ("generation_pre_call", False),
            ("generation_post_call", False),
            ("generation_pre_call", True),
            ("generation_post_call", True),
        ]
        judge_pre = [e for e in rec.events if e.kind == EventKind.GENERATION_PRE][1]
        assert judge_pre.input_preview is None  # nothing for the audit trail to log

    def test_transport_failure_emits_generation_error_then_component_error(self):
        bus, rec = HookBus(), Recorder()
        bus.register(rec)
        with session([RuntimeError("boom")], bus) as m:
            with pytest.raises(RuntimeError):
                m.instruct("Go.", strategy=None)
        assert rec.kinds() == [
            "component_pre_execute",
            "generation_pre_call",
            "generation_error",
            "component_post_error",
        ]
        assert [e.error for e in rec.events if e.kind == EventKind.GENERATION_ERROR] == ["boom"]

    def test_generative_reports_its_component_type(self):
        @generative
        def f(x: str) -> str:
            """Doc."""

        bus, rec = HookBus(), Recorder()
        bus.register(rec)
        with session(['{"result": "r"}'], bus) as m:
            assert f(m, x="a") == "r"
        pre = next(e for e in rec.events if e.kind == EventKind.GENERATION_PRE)
        assert pre.component_type == "SyncGenerativeStub"
        assert "x" in pre.input_text


class TestBlocking:
    def test_a_block_before_generation_stops_the_call(self):
        bus = HookBus()
        bus.register(Recorder(block_on=EventKind.GENERATION_PRE), blocking=True, name="guard")
        transport = ScriptedTransport(["never used"])
        m = start_session("ollama", "granite4.1:3B", transport=transport, bus=bus)
        with pytest.raises(BlockedError) as exc:
            m.instruct("Go.", strategy=None)
        assert transport.calls == []
        assert (exc.value.code, exc.value.reason, exc.value.plugin_name) == ("test_block", "nope", "guard")
        assert exc.value.hook_type == "generation_pre_call"

    def test_a_block_after_generation_still_raises(self):
        bus = HookBus()
        bus.register(Recorder(block_on=EventKind.GENERATION_POST), blocking=True)
        with start_session("ollama", "x", transport=ScriptedTransport(["o"]), bus=bus) as m:
            with pytest.raises(BlockedError):
                m.instruct("Go.", strategy=None)

    def test_observers_still_see_events_when_a_blocker_blocks(self):
        bus, observer = HookBus(), Recorder()
        bus.register(Recorder(block_on=EventKind.GENERATION_PRE), blocking=True, priority=40)
        bus.register(observer, priority=100)
        with start_session("ollama", "x", transport=ScriptedTransport(["o"]), bus=bus) as m:
            with pytest.raises(BlockedError):
                m.instruct("Go.", strategy=None)
        assert "generation_pre_call" in observer.kinds()

    def test_observer_exceptions_do_not_break_the_run(self):
        class Boom:
            async def handle(self, event):
                raise RuntimeError("audit down")

        bus = HookBus()
        bus.register(Boom())
        with start_session("ollama", "x", transport=ScriptedTransport(["fine"]), bus=bus) as m:
            assert m.instruct("Go.", strategy=None).value == "fine"

    def test_blocking_handler_exceptions_fail_closed(self):
        class Boom:
            async def handle(self, event):
                raise RuntimeError("guardian down")

        bus = HookBus()
        bus.register(Boom(), blocking=True)
        with start_session("ollama", "x", transport=ScriptedTransport(["fine"]), bus=bus) as m:
            with pytest.raises(RuntimeError, match="guardian down"):
                m.instruct("Go.", strategy=None)

    def test_emit_works_from_inside_a_running_event_loop(self):
        async def main():
            bus, rec = HookBus(), Recorder()
            bus.register(rec)
            with start_session("ollama", "x", transport=ScriptedTransport(["o"]), bus=bus) as m:
                return m.instruct("Go.", strategy=None).value, rec.kinds()

        value, kinds = asyncio.run(main())
        assert value == "o" and "generation_post_call" in kinds


class TestApiEdges:
    def test_loop_budget_must_be_positive(self):
        with pytest.raises(ValueError, match="at least 1"):
            RepairTemplateStrategy(loop_budget=0)

    def test_unsupported_features_fail_loudly(self):
        with session(["x"]) as m:
            with pytest.raises(NotImplementedError):
                m.instruct("Go.", tool_calls=True)
            with pytest.raises(NotImplementedError):
                m.instruct("Go.", return_sampling_results=True)
        with pytest.raises(NotImplementedError):
            RejectionSamplingStrategy(loop_budget=2, concurrency_budget=2)

    def test_simple_validate_rejects_a_non_bool_result(self):
        r = req("x", validation_fn=simple_validate(lambda s: "yes"))
        with session(["o"]) as m:
            with pytest.raises(ValueError, match="didn't return either bool"):
                m.instruct("Go.", requirements=[r], strategy=RejectionSamplingStrategy(loop_budget=1))

    def test_generative_rejects_disallowed_parameter_names(self):
        with pytest.raises(ValueError, match="disallowed"):

            @generative
            def bad(strategy: str) -> str:
                """Doc."""

    def test_generative_rejects_positional_arguments(self):
        @generative
        def f(x: str) -> str:
            """Doc."""

        with session(['{"result": "r"}']) as m:
            with pytest.raises(TypeError, match="keyword"):
                f(m, "a")

    def test_unknown_backend_is_a_clear_error(self):
        with pytest.raises(ValueError, match="ollama.*openai"):
            start_session("hf", "x")

    def test_judge_unparsable_reply_is_treated_as_failure(self):
        def broken(_):
            raise ValueError("bad")

        r = req("judged")
        r.output_to_bool = broken
        with session(["out", "whatever"]) as m:
            t = m.instruct("Go.", requirements=[r], strategy=RejectionSamplingStrategy(loop_budget=1))
        assert t.value == "out"  # exhausted budget returns the first attempt
