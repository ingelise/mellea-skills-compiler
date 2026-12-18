"""The pi prompt templates must stay identical to the Claude Code commands."""

from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CLAUDE_COMMANDS = _REPO_ROOT / ".claude" / "commands"
_PI_PROMPTS = _REPO_ROOT / ".pi" / "prompts"


def test_same_templates_in_both_dirs():
    claude = {p.name for p in _CLAUDE_COMMANDS.glob("mellea-fy*.md")}
    pi = {p.name for p in _PI_PROMPTS.glob("mellea-fy*.md")}

    assert claude
    assert claude == pi


@pytest.mark.parametrize(
    "name", sorted(p.name for p in _CLAUDE_COMMANDS.glob("mellea-fy*.md"))
)
def test_template_is_identical(name):
    assert (_PI_PROMPTS / name).read_bytes() == (_CLAUDE_COMMANDS / name).read_bytes(), (
        f".pi/prompts/{name} differs from .claude/commands/{name}; edit both copies"
    )


def test_every_runtime_is_fully_wired_for_the_compiler():
    """Adding a Runtime member requires its pin, lint pack, grounding and prompt directive."""
    from mellea_skills_compiler.compile import claude_directives, grounding, lints
    from mellea_skills_compiler.constants import pin_for
    from mellea_skills_compiler.enums import Runtime

    for runtime in Runtime:
        assert pin_for(runtime)
        assert lints.lints_for(runtime)
        assert callable(grounding.write_api_ref)
        overlay = claude_directives.runtime_overlay(runtime)
        # Mellea is described by the step templates themselves; every other runtime needs an overlay.
        assert (overlay == "") == (runtime == Runtime.MELLEA)


def test_skillrt_overlay_is_not_a_second_copy_of_the_templates():
    """The skillrt runtime reuses the mellea-fy templates plus a short overlay (no fork to drift)."""
    from mellea_skills_compiler.compile import claude_directives

    overlay = claude_directives.runtime_overlay("skillrt")
    templates = sum(len(p.read_text()) for p in _CLAUDE_COMMANDS.glob("mellea-fy*.md"))
    assert 0 < len(overlay) < templates / 20
