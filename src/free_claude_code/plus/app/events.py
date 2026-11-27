"""Diffusion des événements vers les fenêtres ouvertes (WebSocket)."""

import asyncio

from free_claude_code.core.json_types import JsonObject

QUEUE_SIZE = 2000


class EventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[JsonObject]] = set()

    def subscribe(self) -> asyncio.Queue[JsonObject]:
        queue: asyncio.Queue[JsonObject] = asyncio.Queue(QUEUE_SIZE)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[JsonObject]) -> None:
        self._subscribers.discard(queue)

    def publish(self, event: JsonObject) -> None:
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # Fenêtre trop lente : on la déconnecte plutôt que de bloquer.
                self._subscribers.discard(queue)

    @property
    def subscribers(self) -> int:
        return len(self._subscribers)
