"""`run --runtime skillrt` executes a Mellea-compiled package with governance, without mellea."""

from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from mellea_skills_compiler.certification import pipeline
from mellea_skills_compiler.enums import (
    GovernanceTaxonomy,
    GuardianMode,
    GuardianScore,
    HookStage,
    Runtime,
)
from mellea_skills_compiler.models import GuardianVerdict, NexusRisk, PolicyManifest
from mellea_skills_compiler.plugins import guardian as gmod

PIPELINE_SRC = textwrap.dedent(
    '''
    from __future__ import annotations

    from mellea import generative, start_session
    from mellea.backends.model_options import ModelOption
    from mellea.stdlib.requirements import req, simple_validate
    from mellea.stdlib.sampling import RepairTemplateStrategy


    @generative
    def shout(text: str) -> str:
        """Set `result` to the text in upper case."""
        ...


    def run_pipeline(query: str) -> str:
        """Answer the query."""
        with start_session("ollama", "granite4.1:3B") as m:
            loud = shout(m, text=query)
        with start_session("ollama", "granite4.1:3B") as m:
            answer = m.instruct(
                "Reply briefly.",
                grounding_context={"query": loud},
                requirements=[req("short", validation_fn=simple_validate(lambda s: len(s) < 99))],
                model_options={ModelOption.SYSTEM_PROMPT: "You are terse."},
                strategy=RepairTemplateStrategy(loop_budget=2),
            )
        return answer.value
    '''
)


class FakeTransport:
    def __init__(self):
        self.calls = []
        self.replies = ['{"result": "HELLO"}', "fine"]

    def chat(self, messages, *, model, schema, options):
        self.calls.append(messages)
        return self.replies.pop(0)


@pytest.fixture
def skill(tmp_path, monkeypatch):
    pkg = tmp_path / "demo_mellea"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "pipeline.py").write_text(PIPELINE_SRC)
    transport = FakeTransport()
    monkeypatch.setattr("skillrt.session.make_transport", lambda backend, **kw: transport)
    yield pkg, transport
    for name in [n for n in sys.modules if n == "demo_mellea" or n.startswith("demo_mellea.")]:
        del sys.modules[name]


def write_manifest(pkg: Path) -> None:
    risk = NexusRisk(
        name="harm",
        description="d",
        guardian_prompt="harm",
        source="t",
        is_native=True,
        taxonomy=GovernanceTaxonomy.IBM_GRANITE_GUARDIAN,
    )
    audit = pkg.parent / "audit" / "01-01-2026_00-00-00"
    audit.mkdir(parents=True)
    PolicyManifest(use_case="t", taxonomy="t", risks=[risk], additional_risks=[]).to_json(
        path=audit / "policy_manifest.json"
    )


def verdict(label):
    return GuardianVerdict(risk="harm", label=label, raw_output="r", hook_stage=HookStage.POST)


def test_runs_without_guardian_and_without_importing_real_mellea(skill):
    pkg, transport = skill
    result = pipeline.run_pipeline(
        pkg, GuardianMode.DISABLED, input="hi", runtime=Runtime.SKILLRT
    )
    assert result.status == "success"
    fixture = json.loads((result.run_dir / "fixture_results.json").read_text())
    assert "fine" in json.dumps(fixture)
    assert len(transport.calls) == 2  # slot + generation; the python validator needs no judge call
    # The alias is removed again afterwards.
    assert "mellea" not in sys.modules or sys.modules["mellea"].__name__ != "skillrt"


def test_audit_mode_records_verdicts_and_audit_trail(skill):
    pkg, _ = skill
    write_manifest(pkg)
    mock = AsyncMock(return_value=[verdict(GuardianScore.NO)])
    with patch.object(gmod, "_call_guardian", new=mock), patch(
        "mellea_skills_compiler.certification.pipeline.InferenceService.guardian_engine",
        return_value=object(),
    ):
        result = pipeline.run_pipeline(
            pkg, GuardianMode.AUDIT, input="hi", runtime=Runtime.SKILLRT
        )
    assert result.status == "success"
    entries = [
        json.loads(l) for l in (result.run_dir / "audit_trail.jsonl").read_text().splitlines()
    ]
    hooks = [e["hook"] for e in entries]
    assert "generation_pre_call" in hooks and "generation_post_call" in hooks
    assert "component_post_success" in hooks
    # Guardian ran on the two real generations (pre + post each), not on a judge call.
    assert mock.await_count == 4
    assert len(result.guardian_verdicts["all_verdicts"]) == 4
    assert all(e["guardian_mode"] == GuardianMode.AUDIT for e in entries)


def test_enforce_mode_blocks_the_fixture(skill):
    pkg, transport = skill
    write_manifest(pkg)
    mock = AsyncMock(return_value=[verdict(GuardianScore.YES)])
    with patch.object(gmod, "_call_guardian", new=mock), patch(
        "mellea_skills_compiler.certification.pipeline.InferenceService.guardian_engine",
        return_value=object(),
    ):
        result = pipeline.run_pipeline(
            pkg, GuardianMode.ENFORCE, input="hi", runtime=Runtime.SKILLRT
        )
    fixture = json.loads((result.run_dir / "fixture_results.json").read_text())
    text = json.dumps(fixture)
    assert '"blocked"' in text
    assert "guardian_input_risk_detected" in text
    assert transport.calls == []  # blocked before any model call
    entries = (result.run_dir / "audit_trail.jsonl").read_text()
    assert "generation_pre_call" in entries  # observers still log a blocked call


def test_default_runtime_is_mellea():
    import inspect

    assert inspect.signature(pipeline.run_pipeline).parameters["runtime"].default == Runtime.MELLEA
    assert inspect.signature(pipeline.full_pipeline).parameters["runtime"].default == Runtime.MELLEA
