"""Event bus broadcasting the agent session to mirror renderers (WebUI).

The TUI renders directly; the bus exists so any number of read-only mirrors
(browser tabs) can replay history and follow the session live.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any


class EventBus:
    """In-memory pub/sub with bounded history for late-joining subscribers."""

    def __init__(self, history_limit: int = 5000) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._history: list[dict[str, Any]] = []
        self._history_limit = history_limit

    def emit(self, event_type: str, **payload: Any) -> dict[str, Any]:
        event = {"type": event_type, "ts": time.time(), **payload}
        self._history.append(event)
        if len(self._history) > self._history_limit:
            del self._history[: len(self._history) - self._history_limit]
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                self._subscribers.discard(queue)
        return event

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=10000)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(queue)

    @property
    def history(self) -> list[dict[str, Any]]:
        return list(self._history)
