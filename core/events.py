"""Event Bus asyncio (master plan §12).

Nessun Redis. Ogni evento è persistito (audit §18) e distribuito ai sottoscrittori
in-process. La dashboard (Fase 5) si collegherà qui tramite WebSocket.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from typing import Any, Awaitable, Callable

log = logging.getLogger("kovara.events")

EVENT_TYPES = (
    "task_created",
    "task_queued",
    "task_started",
    "task_completed",
    "task_completed_degraded",
    "task_failed",
    "task_paused",
    "task_cancelled",
    "task_interrupted",
    "task_recovered",
    "expert_loaded",
    "expert_unloaded",
    "expert_health_changed",
    "expert_model_mismatch",
    "resource_warning",
    "recovery_started",
    "recovery_completed",
    "rollback",
    "memory_update",
    "memory_document_superseded",
)

Handler = Callable[[dict[str, Any]], Awaitable[None]]


class EventBus:
    def __init__(self, persist: Any | None = None) -> None:
        self._subscribers: dict[str, list[Handler]] = defaultdict(list)
        self._persist = persist
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._dispatcher: asyncio.Task | None = None
        self.recent: list[dict[str, Any]] = []

    def subscribe(self, event_type: str, handler: Handler) -> None:
        self._subscribers[event_type].append(handler)

    async def publish(self, event_type: str, task_id: str | None = None, **data: Any) -> dict[str, Any]:
        if event_type not in EVENT_TYPES:
            log.warning("evento di tipo non dichiarato: %s", event_type)
        event = {"type": event_type, "task_id": task_id, "ts": time.time(), "data": data}
        if self._persist is not None:
            await self._persist.record_event(event_type, task_id, data)
        self.recent.append(event)
        if len(self.recent) > 500:
            del self.recent[: len(self.recent) - 500]
        await self._queue.put(event)
        return event

    async def start(self) -> None:
        if self._dispatcher is None or self._dispatcher.done():
            self._dispatcher = asyncio.create_task(self._run())

    async def _run(self) -> None:
        while True:
            event = await self._queue.get()
            for handler in list(self._subscribers.get(event["type"], [])) + list(
                self._subscribers.get("*", [])
            ):
                try:
                    await handler(event)
                except Exception as exc:  # un sottoscrittore non deve bloccare il bus
                    log.exception("errore sottoscrittore %s: %s", event["type"], exc)
            self._queue.task_done()

    async def stop(self) -> None:
        if self._dispatcher is not None:
            await self._queue.join()
            self._dispatcher.cancel()
            try:
                await self._dispatcher
            except asyncio.CancelledError:
                pass
            self._dispatcher = None
