"""Export bundles for skillrt packages depend on skillrt and wire Guardian through it."""

from __future__ import annotations

import ast
import json
import tomllib
from pathlib import Path

import pytest

from mellea_skills_compiler.constants import MELLEA_PIN, SKILLRT_PIN
from mellea_skills_compiler.export import runtime_codegen
from mellea_skills_compiler.export.exporter import Invocation, run_export

TARGETS = ["mcp", "langgraph", "claude-code", "pi"]


def make_skill(tmp_path: Path, runtime: str | None, *, guardian: bool = True) -> Path:
    skill = tmp_path / "demo"
    pkg = skill / "demo_mellea"
    (pkg / "intermediate").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "pipeline.py").write_text("def run_pipeline(query: str) -> str:\n    return query\n")
    (pkg / "melleafy.json").write_text(
        json.dumps(
            {
                "manifest_version": "1.0.0",
                "package_name": "demo_mellea",
                "entry_module": "pipeline",
                "entry_signature": "run_pipeline(query: str) -> str",
                "modality": "synchronous_oneshot",
            }
        )
    )
    if runtime:
        (pkg / "intermediate" / "runtime_directive.json").write_text(json.dumps({"runtime": runtime}))
    if guardian:
        (skill / "policy_manifest.json").write_text("{}")
    return skill


def export(skill: Path, target: str, **kw) -> Path:
    return run_export(Invocation(package_path=skill, target=target, force=True, **kw)).out_path


def texts(out: Path) -> dict[str, str]:
    return {
        str(p.relative_to(out)): p.read_text()
        for p in out.rglob("*")
        if p.is_file() and p.suffix in (".py", ".sh", ".toml", ".md", ".json")
    }


@pytest.mark.parametrize("target", TARGETS)
def test_skillrt_bundle_has_no_mellea_wiring(tmp_path, target):
    out = export(make_skill(tmp_path, "skillrt"), target)
    files = {k: v for k, v in texts(out).items() if not k.startswith("demo_mellea/")}
    joined = "\n".join(files.values())
    assert "mellea.plugins" not in joined and "initialize_plugins" not in joined
    assert "AuditTrailPlugin" not in joined and "GuardianPluginFactory" not in joined
    assert "create_guardian" in joined and "create_audit" in joined and "_runtime.start()" in joined
    for name, text in files.items():
        if name.endswith(".py"):
            ast.parse(text, filename=name)
    pyproject = tomllib.loads(files["pyproject.toml"]) if "pyproject.toml" in files else None
    if pyproject:
        deps = pyproject["project"]["dependencies"]
        assert SKILLRT_PIN in deps and MELLEA_PIN not in deps


@pytest.mark.parametrize("target", TARGETS)
def test_mellea_bundle_is_unchanged(tmp_path, target):
    for runtime in (None, "mellea"):
        out = export(make_skill(tmp_path / str(runtime), runtime), target)
        joined = "\n".join(texts(out).values())
        assert "GuardianPluginFactory.create(" in joined
        assert "from mellea.plugins.manager import initialize_plugins" in joined
        assert "create_guardian" not in joined and "_runtime" not in joined


@pytest.mark.parametrize("target", TARGETS)
def test_explicit_runtime_overrides_the_recorded_one(tmp_path, target):
    out = export(make_skill(tmp_path, "mellea"), target, runtime="skillrt")
    assert "create_guardian" in "\n".join(texts(out).values())


@pytest.mark.parametrize("target", TARGETS)
def test_skillrt_bundle_without_guardian_needs_no_rewrite(tmp_path, target):
    out = export(make_skill(tmp_path, "skillrt", guardian=False), target)
    assert "create_guardian" not in "\n".join(texts(out).values())


def test_enforce_notes_name_the_skillrt_exception(tmp_path):
    out = export(make_skill(tmp_path, "skillrt"), "mcp", enforce=True)
    notes = (out / "EXPORT_NOTES.md").read_text()
    assert "BlockedError" in notes and "PluginViolationError" not in notes


def test_retarget_fails_loudly_when_a_template_changes():
    with pytest.raises(runtime_codegen.RetargetError):
        runtime_codegen._retarget_python(
            "server.py",
            runtime_codegen._GUARDIAN_IMPORT + "x = GuardianPluginFactory.create(a, b, c)\n",
        )


@pytest.mark.parametrize("target", ["claude-code", "pi"])
def test_shell_targets_keep_the_audit_plugin_variable(tmp_path, target):
    run_sh = (export(make_skill(tmp_path, "skillrt"), target) / "scripts" / "run.sh").read_text()
    assert "audit_plugin = _runtime.create_audit(audit_dir / 'runtime_audit.jsonl', guardian_plugin)" in run_sh
    assert "audit_plugin.register()" in run_sh
