"""Compiler side of the runtime switch: grounding, lint packs, directive, pins, wiring."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import skillrt
from mellea_skills_compiler.compile import claude_directives, grounding, lints
from mellea_skills_compiler.compile.backend import CompilationResult
from mellea_skills_compiler.compile.compiler import compile as compile_skill
from mellea_skills_compiler.constants import MELLEA_PIN, SKILLRT_PIN, pin_for
from mellea_skills_compiler.enums import Runtime
from mellea_skills_compiler.toolkit.file_utils import detect_package_runtime
from skillrt import support

REPO_ROOT = Path(__file__).resolve().parents[3]


# ── Pins ────────────────────────────────────────────────────────────────────


def test_skillrt_pin_admits_the_shipped_version():
    from packaging.requirements import Requirement
    from packaging.version import Version

    requirement = Requirement(SKILLRT_PIN)
    assert requirement.name == "skillrt"
    assert Version(skillrt.__version__) in requirement.specifier


def test_pin_for_each_runtime():
    assert pin_for(Runtime.MELLEA) == MELLEA_PIN
    assert pin_for("skillrt") == SKILLRT_PIN
    with pytest.raises(ValueError):
        pin_for("nope")


def test_skillrt_pin_is_not_hardcoded_in_the_directive_source():
    text = (REPO_ROOT / ".claude/data/runtime_skillrt_directive.md").read_text()
    assert "skillrt>=" not in text and "{pin}" in text


# ── Grounding ───────────────────────────────────────────────────────────────


def test_skillrt_api_ref_lists_tier1_modules_and_unsupported(tmp_path):
    path = grounding.write_api_ref(Runtime.SKILLRT, tmp_path)
    assert path.name == "skillrt_api_ref.json"
    data = json.loads(path.read_text())
    assert data["runtime"] == "skillrt" and not data["grounding_unavailable"]
    assert set(data["modules"]) == grounding.SKILLRT_CORE_MODULES
    assert "RepairTemplateStrategy" in data["modules"]["skillrt.stdlib.sampling"]
    assert "simple_validate" in data["modules"]["skillrt.stdlib.requirements"]
    assert {"start_session", "generative"} <= set(data["top_level_exports"])
    assert data["unsupported"]["session_methods"] == list(support.UNSUPPORTED_SESSION_METHODS)
    assert "precondition_requirements" in data["forbidden_param_names"]


def test_api_ref_dispatch_defaults_to_mellea(tmp_path):
    with patch.object(grounding, "write_mellea_api_ref", return_value=tmp_path / "x") as mellea:
        grounding.write_api_ref("mellea", tmp_path)
    mellea.assert_called_once()


# ── Lint packs ──────────────────────────────────────────────────────────────


def test_mellea_pack_is_the_historical_all_lints():
    assert lints.lints_for("mellea") == lints.ALL_LINTS
    assert lints.lint_import_soundness in lints.ALL_LINTS
    assert lints.lint_skillrt_import_soundness not in lints.ALL_LINTS


def test_skillrt_pack_swaps_only_the_runtime_lints():
    mellea_pack, skillrt_pack = lints.lints_for("mellea"), lints.lints_for(Runtime.SKILLRT)
    shared = [f for f in mellea_pack if f not in lints.MELLEA_LINTS]
    assert [f for f in skillrt_pack if f not in lints.SKILLRT_LINTS] == shared
    assert lints.lint_import_soundness not in skillrt_pack
    with pytest.raises(ValueError):
        lints.lints_for("nope")


def _package(tmp_path: Path, **files: str) -> Path:
    pkg = tmp_path / "demo_mellea"
    (pkg / "intermediate").mkdir(parents=True)
    for name, text in files.items():
        (pkg / name).write_text(text)
    grounding.write_skillrt_api_ref(pkg / "intermediate")
    return pkg


def test_skillrt_import_soundness_accepts_skillrt_imports(tmp_path):
    pkg = _package(
        tmp_path,
        **{
            "pipeline.py": "from skillrt import start_session, generative\n"
            "from skillrt.stdlib.sampling import RepairTemplateStrategy\n"
            "from skillrt.backends.model_options import ModelOption\n"
        },
    )
    assert lints.lint_skillrt_import_soundness(pkg).verdict == "pass"


def test_skillrt_import_soundness_rejects_mellea_and_unknown_paths(tmp_path):
    pkg = _package(
        tmp_path,
        **{
            "pipeline.py": "from mellea import start_session\nimport mellea.stdlib.sampling\n",
            "slots.py": "from skillrt.session import Session\n",
        },
    )
    result = lints.lint_skillrt_import_soundness(pkg)
    assert result.verdict == "fail"
    files = sorted((f.file, f.line) for f in result.failures)
    assert files == [("pipeline.py", 1), ("pipeline.py", 2), ("slots.py", 1)]


def test_skillrt_import_soundness_still_flags_mellea_without_grounding(tmp_path):
    pkg = tmp_path / "demo_mellea"
    pkg.mkdir()
    (pkg / "pipeline.py").write_text("import mellea\n")
    assert lints.lint_skillrt_import_soundness(pkg).verdict == "fail"


def test_skillrt_import_soundness_skips_when_nothing_to_check(tmp_path):
    pkg = tmp_path / "demo_mellea"
    pkg.mkdir()
    (pkg / "pipeline.py").write_text("from skillrt import start_session\n")
    assert lints.lint_skillrt_import_soundness(pkg).verdict == "skipped"


def test_unsupported_api_lint_flags_tier2_calls(tmp_path):
    pkg = _package(
        tmp_path,
        **{
            "pipeline.py": (
                "from skillrt import start_session\n"
                "with start_session('ollama', 'granite4.1:3B') as session:\n"
                "    session.react(goal='x')\n"
                "    session.instruct('x', tool_calls=True)\n"
                "    session.instruct('x', return_sampling_results=False)\n"
                "    slot(session, a=1, precondition_requirements=['p'])\n"
                "    other.chat('not a session')\n"
            )
        },
    )
    result = lints.lint_skillrt_unsupported_api(pkg)
    assert result.verdict == "fail"
    assert sorted(f.line for f in result.failures) == [3, 4, 6]


def test_unsupported_api_lint_passes_tier1_code(tmp_path):
    pkg = _package(
        tmp_path,
        **{
            "pipeline.py": (
                "from skillrt import start_session\n"
                "with start_session('ollama', 'granite4.1:3B') as m:\n"
                "    out = m.instruct('x', grounding_context={'a': 'b'}, strategy=None)\n"
            )
        },
    )
    assert lints.lint_skillrt_unsupported_api(pkg).verdict == "pass"


def test_run_lints_selects_the_pack_and_reports_it(tmp_path):
    pkg = _package(tmp_path, **{"pipeline.py": "import mellea\n"})
    ids = [r.lint_id for r in lints.run_lints(pkg, Runtime.SKILLRT).lints]
    assert "skillrt-unsupported-api" in ids
    report = json.loads((pkg / "intermediate" / "step_7_report.json").read_text())
    assert report["overall_verdict"] == "fail"


# ── Directive ───────────────────────────────────────────────────────────────


def test_mellea_overlay_is_empty():
    assert claude_directives.runtime_overlay("mellea") == ""


def test_skillrt_overlay_is_filled_from_code():
    text = claude_directives.runtime_overlay(Runtime.SKILLRT)
    assert SKILLRT_PIN in text
    assert "skillrt_api_ref.json" in text
    for name in (
        *support.UNSUPPORTED_SESSION_METHODS,
        *support.UNSUPPORTED_INSTRUCT_KWARGS,
        *support.UNSUPPORTED_GENERATIVE_KWARGS,
    ):
        assert f"`{name}`" in text
    assert "{" not in text.replace("{}", "")


def test_overlay_names_only_symbols_skillrt_exports():
    import importlib
    import re

    text = claude_directives.runtime_overlay("skillrt")
    for module, names in re.findall(r"from (skillrt[\w.]*) import ([\w, ]+)", text):
        mod = importlib.import_module(module)
        for name in (n.strip() for n in names.split(",")):
            assert hasattr(mod, name), f"{module}.{name} is in the directive but not exported"


def test_system_prompts_carry_the_overlay_only_for_skillrt(tmp_path):
    pkg = tmp_path / "demo_mellea"
    plain = claude_directives.build_system_prompt("ollama", "m", "src", pkg)
    assert "RUNTIME DIRECTIVE" not in plain
    assert plain == claude_directives.build_system_prompt("ollama", "m", "src", pkg, "mellea")
    for prompt in (
        claude_directives.build_system_prompt("ollama", "m", "src", pkg, "skillrt"),
        claude_directives.build_pi_system_prompt(
            "ollama", "m", "src", pkg, tmp_path, tmp_path, "skillrt"
        ),
    ):
        assert "RUNTIME DIRECTIVE" in prompt and SKILLRT_PIN in prompt
        assert prompt.startswith("Run the complete pipeline")


def test_runtime_directive_file_records_runtime(tmp_path):
    claude_directives.write_runtime_directive(tmp_path, "ollama", "m", "src", "skillrt")
    assert json.loads((tmp_path / "runtime_directive.json").read_text())["runtime"] == "skillrt"
    claude_directives.write_runtime_directive(tmp_path, "ollama", "m", "src")
    assert json.loads((tmp_path / "runtime_directive.json").read_text())["runtime"] == "mellea"


def test_detect_package_runtime(tmp_path):
    assert detect_package_runtime(tmp_path) is None
    (tmp_path / "intermediate").mkdir()
    (tmp_path / "intermediate" / "runtime_directive.json").write_text('{"runtime": "skillrt"}')
    assert detect_package_runtime(tmp_path) == "skillrt"
    (tmp_path / "intermediate" / "runtime_directive.json").write_text('{"runtime": "x"}')
    assert detect_package_runtime(tmp_path) is None
    (tmp_path / "intermediate" / "runtime_directive.json").write_text("not json")
    assert detect_package_runtime(tmp_path) is None


# ── compile() wiring, including repair mode ─────────────────────────────────


@pytest.fixture
def spec(tmp_path):
    path = tmp_path / "demo" / "spec.md"
    path.parent.mkdir()
    path.write_text("---\nname: demo\n---\n\n# Demo\n")
    return path


def _backend():
    backend = MagicMock()
    backend.validate_environment.return_value = (True, None)
    backend.compile.side_effect = lambda ctx: CompilationResult(
        success=True, package_dir=ctx.package_dir
    )
    return backend


@pytest.mark.parametrize("repair_mode", [False, True])
@patch("mellea_skills_compiler.compile.compiler.render_writers")
@patch("mellea_skills_compiler.compile.compiler.Console.clear")
@patch("mellea_skills_compiler.compile.compiler.validate")
@patch("mellea_skills_compiler.compile.compiler.write_mellea_doc_index")
@patch("mellea_skills_compiler.compile.compiler.write_mellea_api_ref")
@patch("mellea_skills_compiler.compile.compiler.global_registry.get_backend")
def test_compile_for_skillrt(
    get_backend, mellea_ref, doc_index, validate, _clear, _render, spec, repair_mode
):
    backend = _backend()
    get_backend.return_value = backend

    compile_skill(spec, backend="claude", runtime=Runtime.SKILLRT, repair_mode=repair_mode)

    context = backend.compile.call_args.args[0]
    assert context.runtime == "skillrt" and context.repair_mode is repair_mode
    mellea_ref.assert_not_called()  # nothing from Mellea is introspected
    doc_index.assert_not_called()
    intermediate = context.package_dir / "intermediate"
    assert (intermediate / "skillrt_api_ref.json").exists()
    assert json.loads((intermediate / "runtime_directive.json").read_text())["runtime"] == "skillrt"
    assert validate.call_args.kwargs["runtime"] == Runtime.SKILLRT


@patch("mellea_skills_compiler.compile.compiler.render_writers")
@patch("mellea_skills_compiler.compile.compiler.Console.clear")
@patch("mellea_skills_compiler.compile.compiler.validate")
@patch("mellea_skills_compiler.compile.compiler.write_mellea_doc_index")
@patch("mellea_skills_compiler.compile.compiler.write_mellea_api_ref")
@patch("mellea_skills_compiler.compile.compiler.global_registry.get_backend")
def test_compile_defaults_to_mellea(
    get_backend, mellea_ref, doc_index, validate, _clear, _render, spec
):
    backend = _backend()
    get_backend.return_value = backend
    compile_skill(spec, backend="claude")
    assert backend.compile.call_args.args[0].runtime == "mellea"
    mellea_ref.assert_called_once()
    doc_index.assert_called_once()
    assert validate.call_args.kwargs["runtime"] == Runtime.MELLEA


def test_bob_backend_refuses_other_runtimes(tmp_path):
    from mellea_skills_compiler.compile.backend import CompilationContext
    from mellea_skills_compiler.compile.backends.bob import BOBBackend

    context = CompilationContext(
        spec_path=tmp_path / "spec.md",
        package_dir=tmp_path / "demo_mellea",
        intermediate_dir=tmp_path / "demo_mellea" / "intermediate",
        runtime="skillrt",
    )
    result = BOBBackend().compile(context)
    assert not result.success and "mellea runtime" in result.error_message
