"""The four examples, rewritten to import ``skillrt``, lint and run like the originals."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mellea_skills_compiler.certification import pipeline
from mellea_skills_compiler.compile import grounding, lints
from mellea_skills_compiler.enums import GuardianMode, Runtime
from tests.skillrt.schema_fake import respond
from tests.skillrt.test_equivalence_examples import EXAMPLES, SKILLS, purge


def rewrite_imports(pkg: Path) -> None:
    for path in pkg.rglob("*.py"):
        path.write_text(re.sub(r"\b(from|import) mellea\b", r"\1 skillrt", path.read_text()))


def copy(skill: str, dest: Path) -> Path:
    pkg = dest / SKILLS[skill]
    shutil.copytree(EXAMPLES / skill / SKILLS[skill], pkg, ignore=shutil.ignore_patterns("__pycache__"))
    return pkg


@pytest.mark.parametrize("skill", list(SKILLS))
def test_lint_verdicts_match_after_rewriting_imports(skill, tmp_path):
    pytest.importorskip("mellea", reason="the Mellea-pack baseline imports the original package")
    original = copy(skill, tmp_path / "a")
    rewritten = copy(skill, tmp_path / "b")
    rewrite_imports(rewritten)
    grounding.write_skillrt_api_ref(rewritten / "intermediate")

    before = {r.lint_id: r.verdict for r in lints.run_lints(original, Runtime.MELLEA).lints}
    after = {r.lint_id: r.verdict for r in lints.run_lints(rewritten, Runtime.SKILLRT).lints}

    assert after.pop("skillrt-unsupported-api") == "pass"
    assert after["import-soundness"] in ("pass", "skipped")
    before.pop("import-soundness", None)
    after.pop("import-soundness")
    # The skillrt pack neither adds nor hides a failure the Mellea pack reports.
    assert after == before


def test_rewritten_weather_runs_natively_and_matches(tmp_path, monkeypatch, fake_ollama):
    real_run = subprocess.run
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, *a, **k: subprocess.CompletedProcess(cmd, 0, stdout="Sunny +20C", stderr="")
        if cmd and cmd[0] == "curl"
        else real_run(cmd, *a, **k),
    )
    fake_ollama.responder = respond
    results = {}
    for name, rewrite in (("alias", False), ("native", True)):
        pkg = copy("weather", tmp_path / name)
        if rewrite:
            rewrite_imports(pkg)
        purge(SKILLS["weather"])
        result = pipeline.run_pipeline(
            pkg, GuardianMode.DISABLED, fixture_id="rain_check_city", runtime=Runtime.SKILLRT
        )
        results[name] = (result.run_dir / "fixture_results.json").read_text().replace(str(tmp_path / name), "<W>")
        purge(SKILLS["weather"])
    assert '"status": "success"' in results["native"]
    assert results["alias"] == results["native"]
    assert "mellea" not in sys.modules or sys.modules["mellea"].__name__ != "skillrt"
