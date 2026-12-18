"""Hook bus. Handlers receive ``LLMEvent`` objects and may return a ``Block``.

A handler is any object with ``async handle(event) -> Optional[Block]``.

* Blocking handlers run first, in ascending priority. A returned ``Block``
  raises :class:`BlockedError` and an exception from the handler propagates
  (fail closed).
* Observer handlers run after, in ascending priority, even when a blocking
  handler blocked. Their exceptions are logged and swallowed, so an audit
  failure never changes pipeline behaviour.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import threading
from dataclasses import dataclass
from typing import Any, List, Optional

from skillrt.events import Block, LLMEvent

LOGGER = logging.getLogger("skillrt")


class BlockedError(Exception):
    """Raised when a blocking handler stops the pipeline."""

    def __init__(self, block: Block, hook_type: str, plugin_name: str):
        super().__init__(block.reason)
        self.reason = block.reason
        self.code = block.code
        self.details = block.details
        self.hook_type = hook_type
        self.plugin_name = plugin_name


@dataclass
class _Entry:
    handler: Any
    priority: int
    blocking: bool
    name: str


def _run(coro) -> Any:
    """Run a coroutine to completion from sync code, inside or outside a loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class HookBus:
    def __init__(self) -> None:
        self._entries: List[_Entry] = []
        self._lock = threading.RLock()

    def register(
        self,
        handler: Any,
        *,
        priority: int = 50,
        blocking: bool = False,
        name: Optional[str] = None,
    ) -> None:
        with self._lock:
            self._entries.append(
                _Entry(handler, priority, blocking, name or type(handler).__name__)
            )
            self._entries.sort(key=lambda e: e.priority)

    def unregister(self, handler: Any) -> None:
        with self._lock:
            self._entries = [e for e in self._entries if e.handler is not handler]

    def clear(self) -> None:
        with self._lock:
            self._entries = []

    def __len__(self) -> int:
        return len(self._entries)

    def emit(self, event: LLMEvent) -> None:
        """Deliver ``event``. Raises :class:`BlockedError` on a block."""
        with self._lock:
            entries = list(self._entries)
        if not entries:
            return
        _run(self._emit(event, entries))

    async def _emit(self, event: LLMEvent, entries: List[_Entry]) -> None:
        blocked: Optional[BlockedError] = None
        for entry in (e for e in entries if e.blocking):
            if blocked is not None:
                break
            result = await entry.handler.handle(event)
            if result is not None:
                blocked = BlockedError(result, event.kind.value, entry.name)
        for entry in (e for e in entries if not e.blocking):
            try:
                await entry.handler.handle(event)
            except Exception:  # noqa: BLE001 - observers must not affect the run
                LOGGER.exception("skillrt observer %s failed", entry.name)
        if blocked is not None:
            raise blocked


_DEFAULT_BUS = HookBus()


def get_bus() -> HookBus:
    return _DEFAULT_BUS
