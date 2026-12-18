"""``mellea`` is an optional extra: nothing outside the Mellea adapter may need it."""

from __future__ import annotations

import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

import pytest

from mellea_skills_compiler.constants import MELLEA_PIN

REPO_ROOT = Path(__file__).resolve().parents[2]

BLOCK = textwrap.dedent(
    """
    import importlib.abc, sys

    class _Block(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if name == "mellea" or name.startswith("mellea."):
                raise ModuleNotFoundError(f"No module named {name!r} (blocked)")

    sys.meta_path.insert(0, _Block())
    """
)


def _run(code: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-W", "ignore", "-c", BLOCK + textwrap.dedent(code)],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )


def test_mellea_is_an_optional_extra_not_a_dependency():
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())["project"]
    assert not [d for d in project["dependencies"] if d.lower().startswith("mellea[") or d.lower().startswith("mellea>")]
    assert project["optional-dependencies"]["mellea"] == [MELLEA_PIN]
    # The test environment installs it, so the Mellea-runtime tests keep running.
    assert any(
        d.startswith("mellea-skills-compiler[") and "mellea" in d.split("[")[1].split(",")
        for d in project["optional-dependencies"]["tests"]
    )


def test_every_module_imports_without_mellea_except_the_adapter():
    result = _run(
        """
        import importlib, pkgutil
        import mellea_skills_compiler as pkg

        failed = []
        for m in pkgutil.walk_packages(pkg.__path__, "mellea_skills_compiler."):
            try:
                importlib.import_module(m.name)
            except Exception as exc:
                failed.append(m.name)
        print(sorted(failed))
        leaked = [k for k in sys.modules if k == "mellea" or k.startswith("mellea.")]
        print(leaked)
        """
    )
    assert result.returncode == 0, result.stderr
    failed, leaked = result.stdout.strip().splitlines()[-2:]
    assert failed == "['mellea_skills_compiler.plugins.mellea_adapter']"
    assert leaked == "[]"


def test_cli_help_and_skillrt_runtime_work_without_mellea():
    result = _run(
        """
        from mellea_skills_compiler.plugins.runtimes import get_runtime
        from mellea_skills_compiler.enums import Runtime
        from mellea_skills_compiler.plugins.blocked import blocked_error_types
        from mellea_skills_compiler.plugins.guardian import GuardianPluginFactory
        import mellea_skills_compiler.cli  # noqa: F401

        get_runtime(Runtime.SKILLRT)
        assert [t.__name__ for t in blocked_error_types()] == ["BlockedError"]
        print("ok")
        """
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("ok")


def test_mellea_runtime_says_how_to_install_it():
    result = _run(
        """
        from mellea_skills_compiler.plugins.runtimes import RuntimeNotInstalledError, get_runtime
        from mellea_skills_compiler.enums import Runtime

        try:
            get_runtime(Runtime.MELLEA)
        except RuntimeNotInstalledError as exc:
            print(exc)
        """
    )
    assert result.returncode == 0, result.stderr
    assert "mellea-skills-compiler[mellea]" in result.stdout
    assert "--runtime skillrt" in result.stdout
