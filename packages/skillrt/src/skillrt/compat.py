"""Run code written for Mellea on skillrt, with no ``mellea`` installed.

``alias_as_mellea()`` maps ``mellea``, ``mellea.backends.model_options``,
``mellea.stdlib.sampling`` and ``mellea.stdlib.requirements`` to their skillrt
twins. It is a migration aid for packages compiled before skillrt existed.
Newly compiled packages import ``skillrt`` directly.
"""

from __future__ import annotations

import contextlib
import sys
from typing import Iterator

import skillrt
from skillrt.backends import model_options
from skillrt.stdlib import requirements, sampling

_ALIASES = {
    "mellea": skillrt,
    "mellea.backends": sys.modules["skillrt.backends"],
    "mellea.backends.model_options": model_options,
    "mellea.stdlib": sys.modules["skillrt.stdlib"],
    "mellea.stdlib.sampling": sampling,
    "mellea.stdlib.requirements": requirements,
}


@contextlib.contextmanager
def alias_as_mellea() -> Iterator[None]:
    """Make ``import mellea`` resolve to skillrt inside the block."""
    saved = {name: sys.modules.get(name) for name in _ALIASES}
    sys.modules.update(_ALIASES)
    try:
        yield
    finally:
        for name, old in saved.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old
