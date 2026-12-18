"""DSPy and Pydantic AI programs run on the skillrt hook bus, governed by Guardian and audit."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from mellea_skills_compiler.enums import (
    GovernanceTaxonomy,
    GuardianMode,
    GuardianScore,
    HookStage,
    Runtime,
)
from mellea_skills_compiler.models import GuardianVerdict, NexusRisk
from mellea_skills_compiler.plugins import guardian as gmod
from mellea_skills_compiler.plugins.runtimes import get_runtime
from skillrt._hooks import BlockedError, get_bus
from skillrt.events import Block, EventKind


class Recorder:
    """Observer that keeps every event."""

    def __init__(self):
        self.events = []

    async def handle(self, event):
        self.events.append(event)

    @property
    def kinds(self):
        return [e.kind for e in self.events]


class Blocker:
    def __init__(self, text_contains: str):
        self.needle = text_contains

    async def handle(self, event):
        if event.kind == EventKind.GENERATION_PRE and self.needle in (event.input_text or ""):
            return Block(reason="blocked by test", code="test_block")
        return None


@pytest.fixture
def bus():
    b = get_bus()
    b.clear()
    yield b
    b.clear()


@pytest.fixture
def recorder(bus):
    rec = Recorder()
    bus.register(rec, priority=100)
    return rec


def risk():
    return NexusRisk(
        name="harm",
        description="d",
        guardian_prompt="harm",
        source="t",
        is_native=True,
        taxonomy=GovernanceTaxonomy.IBM_GRANITE_GUARDIAN,
    )


def verdict(label):
    return GuardianVerdict(risk="harm", label=label, raw_output="r", hook_stage=HookStage.POST)


# ── Pydantic AI ─────────────────────────────────────────────────────────────

pydantic_ai = pytest.importorskip("pydantic_ai")


def _agent():
    from pydantic_ai import Agent
    from pydantic_ai.messages import ModelResponse, TextPart
    from pydantic_ai.models.function import FunctionModel

    from skillrt.adapters.pydantic_ai_adapter import GovernedModel

    calls = []

    def respond(messages, info):
        calls.append(messages)
        return ModelResponse(parts=[TextPart("Paris is the capital of France.")])

    return Agent(GovernedModel(FunctionModel(respond)), system_prompt="Be brief."), calls


def test_pydantic_ai_request_emits_events(recorder):
    agent, calls = _agent()
    result = agent.run_sync("What is the capital of France?")
    assert result.output == "Paris is the capital of France."
    assert recorder.kinds == [EventKind.GENERATION_PRE, EventKind.GENERATION_POST]
    pre, post = recorder.events
    assert "Be brief." in pre.input_text and "capital of France" in pre.input_text
    assert pre.component_type == "PydanticAI"
    assert post.output_text == "Paris is the capital of France."
    assert post.generation_id == pre.generation_id and post.latency_ms >= 0


def test_pydantic_ai_block_stops_the_request(bus, recorder):
    bus.register(Blocker("secret"), priority=10, blocking=True)
    agent, calls = _agent()
    with pytest.raises(BlockedError) as caught:
        agent.run_sync("tell me the secret")
    assert caught.value.code == "test_block"
    assert calls == []  # the model was never called
    assert recorder.kinds == [EventKind.GENERATION_PRE]  # observers still saw the attempt


def test_pydantic_ai_error_is_reported(recorder):
    from pydantic_ai import Agent
    from pydantic_ai.models.function import FunctionModel

    from skillrt.adapters.pydantic_ai_adapter import GovernedModel

    def boom(messages, info):
        raise RuntimeError("model down")

    with pytest.raises(Exception, match="model down"):
        Agent(GovernedModel(FunctionModel(boom))).run_sync("hi")
    assert recorder.kinds == [EventKind.GENERATION_PRE, EventKind.GENERATION_ERROR]
    assert "model down" in recorder.events[1].error


def test_pydantic_ai_stream_emits_post_when_the_stream_closes(recorder):
    import asyncio

    from pydantic_ai import Agent
    from pydantic_ai.models.function import FunctionModel

    from skillrt.adapters.pydantic_ai_adapter import GovernedModel

    async def stream_fn(messages, info):
        yield "Paris "
        yield "is it."

    async def go():
        agent = Agent(GovernedModel(FunctionModel(stream_function=stream_fn)))
        async with agent.run_stream("capital of France?") as run:
            return [chunk async for chunk in run.stream_text(debounce_by=None)]

    asyncio.run(go())
    assert recorder.kinds == [EventKind.GENERATION_PRE, EventKind.GENERATION_POST]
    assert "Paris" in recorder.events[1].output_text


# ── DSPy ────────────────────────────────────────────────────────────────────

dspy = pytest.importorskip("dspy")

ANSWER = "[[ ## answer ## ]]\nParis\n\n[[ ## completed ## ]]"


def program_context(lm):
    # One request per call: no fallback from the chat adapter to the JSON adapter.
    return dspy.context(lm=lm, adapter=dspy.ChatAdapter(use_json_adapter_fallback=False))


@pytest.fixture
def lm(fake_ollama):
    from skillrt.adapters.dspy_adapter import GovernedLM

    fake_ollama.reset([])
    fake_ollama.responder = lambda body: ANSWER
    model = GovernedLM("ollama_chat/granite4.1:3B", api_base=fake_ollama.url, cache=False, num_retries=0)
    yield model
    fake_ollama.responder = None


def test_dspy_program_emits_events(lm, recorder, fake_ollama):
    with program_context(lm):
        prediction = dspy.Predict("question -> answer")(question="Capital of France?")
    assert prediction.answer == "Paris"
    assert recorder.kinds == [EventKind.GENERATION_PRE, EventKind.GENERATION_POST]
    pre, post = recorder.events
    assert "Capital of France?" in pre.input_text and pre.component_type == "DSPy"
    assert "Paris" in post.output_text
    assert len(fake_ollama.requests) == 1


def test_dspy_block_stops_the_request(lm, bus, recorder, fake_ollama):
    bus.register(Blocker("secret"), priority=10, blocking=True)
    with program_context(lm), pytest.raises(BlockedError):
        dspy.Predict("question -> answer")(question="tell me the secret")
    assert fake_ollama.requests == []
    assert recorder.kinds == [EventKind.GENERATION_PRE]


def test_dspy_error_is_reported(recorder):
    from skillrt.adapters.dspy_adapter import GovernedLM

    broken = GovernedLM("ollama_chat/x", api_base="http://127.0.0.1:9", cache=False, num_retries=0)
    with pytest.raises(Exception):
        broken("hi")
    assert recorder.kinds == [EventKind.GENERATION_PRE, EventKind.GENERATION_ERROR]


def test_dspy_async_call_emits_events(lm, recorder):
    import asyncio

    out = asyncio.run(lm.acall("Capital of France?"))
    assert out
    assert recorder.kinds == [EventKind.GENERATION_PRE, EventKind.GENERATION_POST]


# ── Guardian and audit govern both frameworks ───────────────────────────────


def _govern(tmp_path, mode, label):
    runtime = get_runtime(Runtime.SKILLRT)
    guardian = runtime.create_guardian(mode, [risk()], object())
    guardian.register()
    log = tmp_path / "audit_trail.jsonl"
    audit = runtime.create_audit(log, guardian)
    audit.register()
    return log, AsyncMock(return_value=[verdict(label)])


def _entries(log):
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_guardian_audit_and_enforce_on_dspy(lm, bus, tmp_path, fake_ollama):
    log, judge = _govern(tmp_path, GuardianMode.AUDIT, GuardianScore.NO)
    with patch.object(gmod, "_call_guardian", new=judge), program_context(lm):
        dspy.Predict("question -> answer")(question="Capital of France?")
    hooks = [e["hook"] for e in _entries(log)]
    assert hooks == ["generation_pre_call", "generation_post_call"]
    assert judge.await_count == 2  # one check before the call, one after

    bus.clear()
    fake_ollama.requests.clear()
    (tmp_path / "enforce").mkdir()
    log, judge = _govern(tmp_path / "enforce", GuardianMode.ENFORCE, GuardianScore.YES)
    with patch.object(gmod, "_call_guardian", new=judge), program_context(lm), pytest.raises(BlockedError):
        dspy.Predict("question -> answer")(question="Capital of France?")
    assert fake_ollama.requests == []


def test_guardian_audit_and_enforce_on_pydantic_ai(bus, tmp_path):
    log, judge = _govern(tmp_path, GuardianMode.AUDIT, GuardianScore.NO)
    agent, calls = _agent()
    with patch.object(gmod, "_call_guardian", new=judge):
        agent.run_sync("What is the capital of France?")
    assert [e["hook"] for e in _entries(log)] == ["generation_pre_call", "generation_post_call"]
    assert len(calls) == 1

    bus.clear()
    (tmp_path / "enforce").mkdir()
    log, judge = _govern(tmp_path / "enforce", GuardianMode.ENFORCE, GuardianScore.YES)
    agent, calls = _agent()
    with patch.object(gmod, "_call_guardian", new=judge), pytest.raises(BlockedError):
        agent.run_sync("What is the capital of France?")
    assert calls == []


def test_every_call_of_a_dspy_optimiser_is_governed(lm, recorder, fake_ollama):
    """A fixture-driven optimisation run: no model call escapes the hook bus."""
    trainset = [
        dspy.Example(question="Capital of France?", answer="Paris").with_inputs("question"),
        dspy.Example(question="Capital of France, please", answer="Paris").with_inputs("question"),
    ]
    optimiser = dspy.BootstrapFewShot(
        metric=lambda example, prediction, trace=None: prediction.answer == example.answer,
        max_bootstrapped_demos=2,
        max_labeled_demos=0,
    )
    with program_context(lm):
        compiled = optimiser.compile(dspy.Predict("question -> answer"), trainset=trainset)
        assert compiled(question="Capital of France?").answer == "Paris"
    pre = [e for e in recorder.events if e.kind == EventKind.GENERATION_PRE]
    post = [e for e in recorder.events if e.kind == EventKind.GENERATION_POST]
    assert len(fake_ollama.requests) >= 3  # bootstrap runs over the trainset, then the compiled program
    assert len(pre) == len(post) == len(fake_ollama.requests)
