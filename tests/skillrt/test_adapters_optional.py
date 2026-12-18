"""The framework adapters are optional: skillrt itself never imports them."""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

BLOCK = textwrap.dedent(
    """
    import importlib.abc, sys

    class _Block(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if name.split(".")[0] in ("dspy", "pydantic_ai"):
                raise ModuleNotFoundError(f"No module named {name!r} (blocked)")

    sys.meta_path.insert(0, _Block())
    """
)


def run(code: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-W", "ignore", "-c", BLOCK + textwrap.dedent(code)],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )


def test_skillrt_imports_without_either_framework():
    result = run(
        """
        import skillrt, skillrt.adapters, skillrt.compat
        from skillrt import start_session, generative
        print("ok", [m for m in sys.modules if m.split(".")[0] in ("dspy", "pydantic_ai")])
        """
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok []"


def test_adapter_import_names_the_missing_framework():
    for module, extra in (
        ("skillrt.adapters.dspy_adapter", "dspy"),
        ("skillrt.adapters.pydantic_ai_adapter", "pydantic-ai"),
    ):
        result = run(
            f"""
            try:
                import {module}
            except ImportError as exc:
                print(exc)
            """
        )
        assert result.returncode == 0, result.stderr
        assert f"mellea-skills-compiler[{extra}]" in result.stdout
