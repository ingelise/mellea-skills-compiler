"""Step 4 gate: the four canonical examples behave identically under both runtimes."""

from __future__ import annotations

import importlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("mellea", reason="compares against the Mellea runtime")

from mellea_skills_compiler.certification import pipeline
from mellea_skills_compiler.enums import GuardianMode, Runtime
from unittest.mock import AsyncMock, patch

from mellea_skills_compiler.enums import GovernanceTaxonomy, GuardianScore, HookStage
from mellea_skills_compiler.models import GuardianVerdict, NexusRisk, PolicyManifest
from mellea_skills_compiler.plugins import guardian as gmod
from tests.skillrt.schema_fake import respond

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
SKILLS = {
    "weather": "weather_mellea",
    "sentry-find-bugs": "sentry_find_bugs_mellea",
    "superpowers-systematic-debugging": "superpowers_systematic_debugging_mellea",
    "clawdefender": "clawdefender_mellea",
}


def write_manifest(work: Path) -> None:
    risk = NexusRisk(
        name="harm", description="d", guardian_prompt="harm", source="t",
        is_native=True, taxonomy=GovernanceTaxonomy.IBM_GRANITE_GUARDIAN,
    )
    audit = work / "audit" / "01-01-2026_00-00-00"
    audit.mkdir(parents=True)
    PolicyManifest(use_case="t", taxonomy="t", risks=[risk], additional_risks=[]).to_json(
        path=audit / "policy_manifest.json"
    )


def guardian_verdicts(*args, **kwargs):
    return [GuardianVerdict(risk="harm", label=GuardianScore.NO, raw_output="r", hook_stage=HookStage.POST)]


def purge(package: str) -> None:
    for name in [n for n in sys.modules if n in (package, "fixtures") or n.startswith((package + ".", "fixtures."))]:
        del sys.modules[name]


def run_once(tmp_path, skill, runtime, fake, mode=GuardianMode.DISABLED):
    package = SKILLS[skill]
    work = tmp_path / runtime.value
    work.mkdir()
    shutil.copytree(EXAMPLES / skill / package, work / package, ignore=shutil.ignore_patterns("__pycache__"))
    fixture_ids = sorted(p.stem for p in (work / package / "fixtures").glob("*.py") if p.stem != "__init__")
    if mode != GuardianMode.DISABLED:
        write_manifest(work)
    outputs, requests, trails = {}, {}, {}
    for fid in fixture_ids:
        purge(package)
        fake.responder = respond
        fake.requests.clear()
        result = pipeline.run_pipeline(work / package, mode, fixture_id=fid, runtime=runtime)
        purge(package)
        rows = json.loads((result.run_dir / "fixture_results.json").read_text().replace(str(work), "<WORK>"))
        outputs[fid] = rows
        requests[fid] = sorted(json.dumps(r, sort_keys=True) for r in fake.requests)
        trail = result.run_dir / "audit_trail.jsonl"
        if trail.exists():
            trails[fid] = [json.loads(l) for l in trail.read_text().replace(str(work), "<WORK>").splitlines()]
        time.sleep(1.05)  # run directories are named to the second
    return outputs, requests, trails


@pytest.mark.parametrize("skill", list(SKILLS))
def test_example_equivalent(skill, tmp_path, monkeypatch, fake_ollama):
    real_run = subprocess.run

    def fake_curl(cmd, *a, **kw):
        if cmd and cmd[0] == "curl":
            return subprocess.CompletedProcess(cmd, 0, stdout="Sunny +20C", stderr="")
        return real_run(cmd, *a, **kw)

    monkeypatch.setattr(subprocess, "run", fake_curl)
    m_out, m_req, _ = run_once(tmp_path, skill, Runtime.MELLEA, fake_ollama)
    s_out, s_req, _ = run_once(tmp_path, skill, Runtime.SKILLRT, fake_ollama)
    assert m_out.keys() == s_out.keys() and m_out
    for fid in m_out:
        assert m_req[fid] == s_req[fid], f"{fid}: model requests differ"
        assert m_out[fid] == s_out[fid], f"{fid}: fixture results differ"


VOLATILE = {"timestamp", "ts", "time", "run_id", "latency_ms", "generation_id", "request_id", "session_id", "tool_call_id", "execution_time_ms", "correlation_id"}


def scrub(value):
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items() if k not in VOLATILE and "time" not in k and not k.endswith("_id")}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


@pytest.mark.parametrize("skill", list(SKILLS))
def test_audit_trail_equivalent(skill, tmp_path, monkeypatch, fake_ollama):
    real_run = subprocess.run

    def fake_curl(cmd, *a, **kw):
        if cmd and cmd[0] == "curl":
            return subprocess.CompletedProcess(cmd, 0, stdout="Sunny +20C", stderr="")
        return real_run(cmd, *a, **kw)

    monkeypatch.setattr(subprocess, "run", fake_curl)
    with patch.object(gmod, "_call_guardian", new=AsyncMock(side_effect=guardian_verdicts)), patch(
        "mellea_skills_compiler.certification.pipeline.InferenceService.guardian_engine",
        return_value=object(),
    ):
        m_out, _, m_trail = run_once(tmp_path, skill, Runtime.MELLEA, fake_ollama, GuardianMode.AUDIT)
        s_out, _, s_trail = run_once(tmp_path, skill, Runtime.SKILLRT, fake_ollama, GuardianMode.AUDIT)
    assert m_out == s_out
    assert m_trail.keys() == s_trail.keys()
    assert m_trail or skill == "clawdefender"  # clawdefender makes no model calls
    for fid in m_trail:
        a, b = scrub(m_trail[fid]), scrub(s_trail[fid])
        # Mellea's observers are fire-and-forget, so cross-hook order is not stable:
        # compare the entries as a multiset and the order within each hook type.
        assert sorted(map(json.dumps, a)) == sorted(map(json.dumps, b)), f"{fid}: audit entries differ"
        for hook in {e["hook"] for e in a}:
            assert [e for e in a if e["hook"] == hook] == [e for e in b if e["hook"] == hook], f"{fid}: {hook} order differs"
