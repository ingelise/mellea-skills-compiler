"""A package compiled for Mellea runs on skillrt with mellea blocked."""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

SCRIPT = textwrap.dedent(
    """
    import importlib.abc, json, sys

    class Blocker(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path, target=None):
            if name == "mellea" or name.startswith("mellea."):
                raise ImportError("real mellea is blocked: " + name)

    sys.meta_path.insert(0, Blocker())
    sys.path.insert(0, {package_root!r})

    import skillrt.session as session
    from skillrt.compat import alias_as_mellea

    class Fake:
        def __init__(self, replies):
            self.replies = list(replies)
            self.calls = []
        def chat(self, messages, *, model, schema, options):
            self.calls.append({{"messages": messages, "schema": schema}})
            return self.replies.pop(0)

    fake = Fake(json.loads({replies!r}))
    session.make_transport = lambda backend, **kw: fake

    with alias_as_mellea():
        import weather_mellea.pipeline as p
        import mellea
        assert mellea.__name__ == "skillrt"
        p.fetch_weather = lambda location, params: "WEATHER[" + location + params + "]"
        out = p.run_pipeline({query!r})
    print(json.dumps({{"out": out, "calls": len(fake.calls),
                      "schemas": [c["schema"]["title"] if c["schema"] else None for c in fake.calls]}}))
    """
)


def run_weather(query: str, replies: list[str]) -> dict:
    import json

    script = SCRIPT.format(
        package_root=str(REPO / "examples" / "weather"),
        replies=json.dumps(replies),
        query=query,
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, cwd=str(REPO)
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_in_scope_query_runs_end_to_end():
    out = run_weather(
        "What's the weather in Dublin?",
        [
            '{"result": "Dublin"}',
            '{"query_type": "current_summary", "location": "Dublin", "out_of_scope_reason": null}',
        ],
    )
    assert out["out"].startswith("WEATHER[Dublin")
    assert out["calls"] == 2
    assert out["schemas"] == ["ExtractLocationResponse", "WeatherIntent"]


def test_out_of_scope_query_short_circuits():
    out = run_weather(
        "Weather in Paris in 1990?",
        [
            '{"result": "Paris"}',
            '{"query_type": "out_of_scope", "location": "Paris", "out_of_scope_reason": "historical"}',
        ],
    )
    assert "outside the scope" in out["out"]


@pytest.mark.parametrize("name", ["sentry-find-bugs", "superpowers-systematic-debugging", "clawdefender"])
def test_other_examples_import_under_the_alias(name):
    pkg_dir = next((REPO / "examples" / name).glob("*_mellea"))
    script = textwrap.dedent(
        f"""
        import importlib.abc, sys
        class Blocker(importlib.abc.MetaPathFinder):
            def find_spec(self, n, p, t=None):
                if n == "mellea" or n.startswith("mellea."):
                    raise ImportError("blocked " + n)
        sys.meta_path.insert(0, Blocker())
        sys.path.insert(0, {str(pkg_dir.parent)!r})
        from skillrt.compat import alias_as_mellea
        with alias_as_mellea():
            import importlib
            importlib.import_module({pkg_dir.name!r} + ".pipeline")
        print("imported")
        """
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
