"""Runtime governance plugins.

Core logic (``guardian``, ``audit``) is runtime neutral and consumes
``runtime.events.LLMEvent``. ``mellea_adapter`` is the only module here that
imports ``mellea``.
"""

from abc import ABC, abstractmethod

from mellea_skills_compiler.toolkit.logging import configure_logger


LOGGER = configure_logger()


class BasePlugin(ABC):
    """Base for governance plugins.

    ``register`` and ``deregister`` come from the runtime adapter (see
    ``MelleaRegistration``). Runtime-neutral cores have none.
    """

    @abstractmethod
    def summary() -> dict:
        raise NotImplementedError
