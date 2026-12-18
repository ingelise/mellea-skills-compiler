#!/usr/bin/env python3
"""Install mellea-skills-compiler without the ``mellea`` package.

``ai-atlas-nexus`` declares an unpinned ``mellea`` requirement, so ``pip install`` always
pulls Mellea in. Nothing in this project needs it unless you run with ``--runtime mellea``
(it is only imported lazily). This script resolves everything the normal way, drops
``mellea`` from the result, and installs the rest with ``--no-deps``.

    python scripts/install_without_mellea.py [--python /path/to/python] [--extra dspy ...]

Run it inside the virtual environment you want to install into. ``skillrt`` is installed from
``packages/skillrt`` until it is published to an index.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OWN = {"mellea-skills-compiler", "skillrt"}
DROP = {"mellea"}


def pip(python: str, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PIP_USER": "0"}
    return subprocess.run([python, "-m", "pip", *args], check=True, env=env, capture_output=True, text=True)


def resolve(python: str, target: str, extra_args: list[str]) -> list[str]:
    """Pinned requirement lines pip would install for ``target`` (``mellea`` included)."""
    with tempfile.NamedTemporaryFile(suffix=".json") as report:
        pip(python, "install", "--dry-run", "--ignore-installed", "--report", report.name, target, *extra_args)
        installs = json.load(open(report.name))["install"]
    return [
        f"{i['metadata']['name']}=={i['metadata']['version']}"
        for i in installs
        if i["metadata"]["name"].lower().replace("_", "-") not in OWN
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--extra", action="append", default=[], help="extra to include (dspy, pydantic-ai)")
    parser.add_argument("--index-arg", action="append", default=[], help="extra pip argument, e.g. --extra-index-url=URL")
    parser.add_argument("--print-only", action="store_true", help="print the requirement list and exit")
    args = parser.parse_args()

    target = str(REPO) + (f"[{','.join(args.extra)}]" if args.extra else "")
    skillrt = str(REPO / "packages" / "skillrt")
    # skillrt is not on an index yet, so resolve the rest with it installed from the checkout.
    requirements = [
        r for r in resolve(args.python, target, [skillrt, *args.index_arg])
        if r.split("==")[0].lower() not in DROP
    ]
    if args.print_only:
        print("\n".join(requirements))
        return 0

    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as handle:
        handle.write("\n".join(requirements) + "\n")
    pip(args.python, "install", "--no-deps", "-r", handle.name, *args.index_arg)
    pip(args.python, "install", "--no-deps", skillrt, str(REPO))
    print(f"installed {len(requirements)} dependencies plus skillrt and mellea-skills-compiler; mellea was left out")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
