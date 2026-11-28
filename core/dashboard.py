"""Distributore live per la dashboard (FASE 5, opzione B).

I WebSocket non interrogano il Core a raffica: il Core spinge.

Sicurezza e RAM:
- ogni client ha una coda in uscita **limitata** (`max_queue`): se il browser e'
  lento o fermo i frame vecchi vengono scartati e il fatto e contato
  (`dropped_frames`), cosi' una pagina aperta non puo' far crescere la RAM;
- un solo scrivente per connessione: hub, heartbeat e risposte passano tutti da
  una coda, niente `send()` concorrenti sullo stesso WebSocket;
- numero massimo di connessioni live (`max_clients`);
- nessuna credenziale conservata qui: l'autenticazione avviene in `core.api`
  con `core.security.verify_api_key`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Awaitable, Callable

log = logging.getLogger("kovara.dashboard")

MAX_CLIENTS = 8
MAX_QUEUE = 60
MAX_OUTGOING = 120


class DashboardHub:
    def __init__(self, max_clients: int = MAX_CLIENTS, max_queue: int = MAX_QUEUE) -> None:
        self.max_clients = max_clients
        self.max_queue = max_queue
        self._clients: dict[str, asyncio.Queue] = {}
        self.dropped_frames = 0
        self.frames_sent = 0
        self.started_at = time.time()
        self.last_event_type: str | None = None
        self.last_resource_ts: float | None = None

    # ---------------- gestione client ----------------

    def attach(self) -> tuple[str, asyncio.Queue]:
        if len(self._clients) >= self.max_clients:
            raise RuntimeError(f"dashboard: massimo {self.max_clients} connessioni live")
        client_id = uuid.uuid4().hex[:12]
        queue: asyncio.Queue = asyncio.Queue(maxsize=self.max_queue)
        self._clients[client_id] = queue
        log.info("dashboard client collegato %s (totale %s)", client_id, len(self._clients))
        return client_id, queue

    def detach(self, client_id: str) -> None:
        if self._clients.pop(client_id, None) is not None:
            log.info("dashboard client scollegato %s (totale %s)", client_id, len(self._clients))

    @property
    def clients(self) -> int:
        return len(self._clients)

    def stats(self) -> dict[str, Any]:
        return {
            "clients": len(self._clients),
            "max_clients": self.max_clients,
            "queue_size": self.max_queue,
            "frames_sent": self.frames_sent,
            "dropped_frames": self.dropped_frames,
            "last_event_type": self.last_event_type,
            "last_resource_ts": self.last_resource_ts,
            "uptime_s": round(time.time() - self.started_at, 1),
        }

    # ---------------- distribuzione ----------------

    def _publish(self, frame: dict[str, Any]) -> None:
        for client_id, queue in list(self._clients.items()):
            if queue.full():
                try:
                    queue.get_nowait()  # scarta il frame piu' vecchio
                    self.dropped_frames += 1
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(frame)
                self.frames_sent += 1
            except asyncio.QueueFull:
                self._clients.pop(client_id, None)
                log.warning("dashboard client %s rimosso: coda piena", client_id)

    def note_resources(self, snapshot: dict[str, Any]) -> None:
        self.last_resource_ts = snapshot.get("ts")
        self._publish({"type": "resources", "data": snapshot})

    async def note_event(self, event: dict[str, Any]) -> None:
        """Sottoscrittore di EventBus (tipo '*'): la firma async e richiesta dal bus."""
        self.last_event_type = event.get("type")
        self._publish({
            "type": "event",
            "data": {
                "ts": event.get("ts", time.time()),
                "event_type": event.get("type"),
                "task_id": event.get("task_id"),
                "data": event.get("data") or {},
            },
        })


class DashboardSession:
    """Una connessione live. Un solo scrivente, code limitate, heartbeat attivo."""

    def __init__(
        self,
        websocket: Any,
        hub: DashboardHub,
        settings: Any,
        principal: str,
        source: str = "unknown",
    ) -> None:
        self.ws = websocket
        self.hub = hub
        self.settings = settings
        self.principal = principal
        self.source = source
        self.client_id: str | None = None
        self.out: asyncio.Queue = asyncio.Queue(maxsize=MAX_OUTGOING)
        self.dropped_outgoing = 0
        self.frames_out = 0
        self.requests = 0
        self.connected_at = time.time()
        self._tasks: list[asyncio.Task] = []
        self._queue: asyncio.Queue | None = None
        self._closed_reason: str | None = None

    # ---------------- uscita (unico scrivente) ----------------

    def _push(self, frame: dict[str, Any]) -> None:
        if self.out.full():
            try:
                self.out.get_nowait()
                self.dropped_outgoing += 1
            except asyncio.QueueEmpty:
                pass
        try:
            self.out.put_nowait(frame)
        except asyncio.QueueFull:
            self.dropped_outgoing += 1

    async def send(self, frame: dict[str, Any]) -> None:
        self._push(frame)

    async def _sender(self) -> None:
        while True:
            frame = await self.out.get()
            await self.ws.send_json(frame)
            self.frames_out += 1

    async def _bridge(self) -> None:
        while self._queue is not None:
            frame = await self._queue.get()
            self._push(frame)

    async def _heartbeat(self) -> None:
        interval = max(5.0, float(self.settings.ws_heartbeat_s))
        while True:
            await asyncio.sleep(interval)
            self._push({
                "type": "ping",
                "ts": time.time(),
                "session": {
                    "frames_out": self.frames_out,
                    "dropped_outgoing": self.dropped_outgoing,
                    "requests": self.requests,
                },
            })

    # ---------------- ingresso ----------------

    async def serve_requests(
        self, snapshot_factory: Callable[[], Awaitable[dict[str, Any]]]
    ) -> None:
        """Elabora le richieste del client fino alla chiusura della connessione."""
        while True:
            message = await self.ws.receive()
            if message.get("type") == "websocket.disconnect":
                self._closed_reason = f"disconnect codice {message.get('code')}"
                return
            raw = message.get("text") or message.get("bytes") or ""
            try:
                frame = json_loads(raw)
            except ValueError as exc:
                self._push({"type": "error", "detail": f"frame non valido: {exc}"})
                continue
            self.requests += 1
            action = frame.get("action") if isinstance(frame, dict) else None
            if action == "ping":
                self._push({"type": "pong", "client_ts": frame.get("ts"), "ts": time.time()})
            elif action == "resample":
                self._push({"type": "snapshot", "data": await snapshot_factory()})
            elif action == "stats":
                self._push({"type": "hub", "data": self.hub.stats()})
            else:
                self._push({"type": "error", "detail": f"azione non nota: {action}"})

    # ---------------- ciclo di vita ----------------

    async def start(self) -> dict[str, Any]:
        self.client_id, self._queue = self.hub.attach()
        self._tasks = [
            asyncio.create_task(self._sender(), name=f"kovara-dash-send-{self.client_id}"),
            asyncio.create_task(self._bridge(), name=f"kovara-dash-bridge-{self.client_id}"),
            asyncio.create_task(self._heartbeat(), name=f"kovara-dash-beat-{self.client_id}"),
        ]
        return {"client_id": self.client_id, "hub": self.hub.stats()}

    async def close(self) -> None:
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        if self.client_id is not None:
            self.hub.detach(self.client_id)
            self.client_id = None

    def stats(self) -> dict[str, Any]:
        return {
            "client_id": self.client_id,
            "principal": self.principal,
            "source": self.source,
            "connected_s": round(time.time() - self.connected_at, 1),
            "frames_out": self.frames_out,
            "dropped_outgoing": self.dropped_outgoing,
            "requests": self.requests,
            "closed_reason": self._closed_reason,
        }


def json_loads(raw: Any) -> Any:
    text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
    return json.loads(text)
