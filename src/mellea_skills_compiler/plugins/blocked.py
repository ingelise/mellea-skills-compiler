"""Exception types that mean "a governance plugin blocked this call"."""

from __future__ import annotations

from typing import Tuple, Type


def blocked_error_types() -> Tuple[Type[BaseException], ...]:
    """Block errors from every runtime that is importable.

    ``skillrt`` is always present. Mellea's ``PluginViolationError`` is added
    when ``mellea`` is installed, so a run on one runtime still recognises
    blocks raised by the other.
    """
    from skillrt._hooks import BlockedError

    types: list[Type[BaseException]] = [BlockedError]
    try:
        from mellea.plugins import PluginViolationError

        types.append(PluginViolationError)
    except ImportError:
        pass
    return tuple(types)
