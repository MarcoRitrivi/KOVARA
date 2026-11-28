"""Model Manager (master plan §7).

Cosa fa realmente in FASE 1:
- health check degli esperti via HTTP /health;
- lettura dei modelli realmente serviti via /v1/models;
- gate di ammissione: un task non parte se l'esperto richiesto non e'
  effettivamente caricato (il server llama.cpp accetta id arbitrari e risponde
  comunque col modello caricato: senza questo gate il Router otterrebbe
  silenziosamente la risposta dall'esperto sbagliato);
- un solo modello generativo per host: semaforo per esperto (max_concurrency) e
  lock per host: su un endpoint gestito da llama-swap un secondo modello non puo'
  essere ammesso mentre un altro modello sta servendo (lo swap scaricherebbe il
  modello in uso a meta' richiesta);
- protezione Nomic: l'esperto 'memory' e' protetto, non viene mai negato ne'
  sostituito, e non esiste alcun percorso di arresto/swap.

Cosa NON fa (non dichiarato funzionante):
- non avvia ne' ferma llama-swap: la gestione dei servizi systemd resta manuale
  (scripts/jetson_migrate_to_llama_swap.sh e scripts/jetson_rollback_llama_swap.sh);
- lo swap dei modelli e' demandato a llama-swap, che KOVARA si limita a verificare.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

from .config import ExpertSpec, Settings
from .db import Database
from .events import EventBus
from .experts import ExpertClient
from .logging_setup import redact_error
from .resources import ResourceMonitor

log = logging.getLogger("kovara.model_manager")


# Motivi di CAPACITA': l'esperto esiste, il modello pure, ma in questo momento il posto e'
# occupato (max_concurrency = 1 e un solo modello generativo per host). Non e' un errore del
# task: sotto carico va atteso, non punito.
CAPACITY_REASONS = {"esperto occupato", "host expert occupato", "semaforo esaurito"}


class ModelUnavailable(Exception):
    def __init__(self, expert: str, reason: str, detail: str = "",
                 transient: bool | None = None) -> None:
        super().__init__(f"{expert}: {reason} {detail}".strip())
        self.expert = expert
        self.reason = reason
        self.detail = detail
        self.transient = reason in CAPACITY_REASONS if transient is None else transient


def basename_of(model_ref: str | None) -> str:
    if not model_ref:
        return ""
    return model_ref.rstrip("/\\").split("/")[-1].split("\\")[-1].lower()


_MODEL_FLAG_RE = re.compile(r"(?:--model|-m|--path)\s+([^\s]+)", re.IGNORECASE)


def loaded_paths_from_swap(entry: dict[str, Any]) -> list[str]:
    """Estrae i percorsi dei GGUF caricati dalle voci di llama-swap /running."""
    out: list[str] = []
    for key in ("cmd", "command"):
        value = entry.get(key)
        if isinstance(value, str):
            for match in _MODEL_FLAG_RE.finditer(value):
                out.append(match.group(1))
    model = entry.get("model")
    if isinstance(model, str) and model:
        out.append(model)
    return out


@dataclass
class ExpertStatus:
    name: str
    installed: bool
    protected: bool
    healthy: bool
    served_models: list[str] = field(default_factory=list)
    expected_model: str | None = None
    matches: bool = False
    last_error: str | None = None
    latency_ms: int | None = None
    swap_managed: bool = False
    swap_loaded: bool = False
    checked_at: float = field(default_factory=time.time)
    in_flight: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "installed": self.installed,
            "protected": self.protected,
            "healthy": self.healthy,
            "served_models": self.served_models,
            "expected_model": self.expected_model,
            "matches": self.matches,
            "last_error": self.last_error,
            "latency_ms": self.latency_ms,
            "swap_managed": self.swap_managed,
            "swap_loaded": self.swap_loaded,
            "checked_at": self.checked_at,
            "in_flight": self.in_flight,
        }


class ModelManager:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        bus: EventBus,
        client: ExpertClient,
        monitor: ResourceMonitor,
    ) -> None:
        self.settings = settings
        self.db = db
        self.bus = bus
        self.client = client
        self.monitor = monitor
        self._cache: dict[str, ExpertStatus] = {}
        self._semaphores: dict[str, asyncio.Semaphore] = {
            name: asyncio.Semaphore(max(1, spec.max_concurrency))
            for name, spec in settings.experts.items()
        }
        self._host_locks: dict[str, asyncio.Lock] = {}
        self._held: dict[str, list[Any]] = {}
        self._in_flight: dict[str, int] = {name: 0 for name in settings.experts}

    # ---------------- stato ----------------

    async def probe(self, name: str) -> ExpertStatus:
        spec = self._spec(name)
        health = await self.client.health(spec)
        expected = spec.model_id
        swap_managed = False
        swap_loaded = False
        served: list[str] = []

        if health["ok"] and spec.role in ("completion", "image"):
            running = await self.client.running(spec)
            if running is not None:
                # Endpoint gestito da llama-swap. /v1/models elenca i modelli che
                # llama-swap e' in grado di servire (anche scaricati): e' la prova
                # che il modello e' raggiungibile. /running elenca invece quelli
                # davvero in RAM: e' la prova che sono gia' caricati.
                swap_managed = True
                configured = await self.client.models(spec)
                loaded: list[str] = []
                for entry in running:
                    loaded.extend(loaded_paths_from_swap(entry))
                served = loaded + [c for c in configured if c not in loaded]
                swap_loaded = any(
                    basename_of(expected) == basename_of(x) for x in loaded
                )
            else:
                # llama-server diretto: /v1/models dice solo il modello caricato.
                served = await self.client.models(spec)
                swap_loaded = any(
                    basename_of(expected) == basename_of(x) for x in served
                )

        matchable = bool(expected)  # niente modello dichiarato -> niente da confrontare
        matches = matchable and any(
            basename_of(expected) == basename_of(s) for s in served
        )
        status = ExpertStatus(
            name=name,
            installed=spec.installed,
            protected=spec.protected,
            healthy=bool(health["ok"]),
            served_models=served,
            expected_model=expected,
            matches=matches,
            last_error=None if health["ok"] else health.get("detail"),
            latency_ms=health.get("latency_ms"),
            swap_managed=swap_managed,
            swap_loaded=swap_loaded,
            in_flight=self._in_flight.get(name, 0),
        )
        previous = self._cache.get(name)
        self._cache[name] = status
        await self.db.upsert_expert_state(
            name=name,
            status="online" if status.healthy else "offline",
            loaded_model=served[0] if served else None,
            expected_model=expected,
            last_error=status.last_error,
            validated=(status.matches if matchable else status.healthy) and spec.installed,
            in_flight=status.in_flight,
        )
        if previous and previous.healthy != status.healthy:
            await self.bus.publish(
                "expert_health_changed", None, expert=name, healthy=status.healthy,
                detail=status.last_error or "ok",
            )
        # Un esperto senza modello dichiarato (il servizio embedding Nomic ha model_id null) non
        # puo' essere in mismatch: pubblicarlo ogni probe e' solo rumore. Misurato: 29 eventi
        # expert_model_mismatch con expected=null e served=[] (llama-embed non espone /v1/models).
        if status.healthy and spec.installed and matchable and not status.matches:
            await self.bus.publish(
                "expert_model_mismatch", None, expert=name, expected=expected, served=served
            )
        return status

    async def status(self, refresh: bool = False) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for name in self.settings.experts:
            cached = self._cache.get(name)
            fresh = (
                cached
                and (time.time() - cached.checked_at) < self.settings.health_cache_ttl_s
            )
            status = await self.probe(name) if (refresh or not fresh) else cached
            out[name] = status.to_dict()
        return out

    # ---------------- gate di ammissione ----------------

    def _spec(self, name: str) -> ExpertSpec:
        spec = self.settings.experts.get(name)
        if spec is None:
            raise ModelUnavailable(name, "esperto non definito")
        return spec

    async def evaluate(self, name: str) -> tuple[bool, str]:
        """Verifica di sola lettura: dice se un esperto sarebbe ammissibile
        adesso, senza prenotare il semaforo (usato per le anteprime)."""
        spec = self._spec(name)
        status = await self.probe(name)
        if not status.healthy:
            return False, status.last_error or "servizio non raggiungibile"
        if not spec.installed:
            return False, "modello non installato"
        if spec.role in ("completion", "image") and spec.model_id and not status.matches:
            return False, f"modello non caricato (serviti: {status.served_models})"
        ok, reasons = self.monitor.guard()
        if not ok:
            return False, "; ".join(reasons)
        if self._in_flight.get(name, 0) >= max(1, spec.max_concurrency):
            return False, "esperto occupato"
        return True, "ammissibile"

    async def admit(self, name: str) -> ExpertSpec:
        """Verifica prima dell'uso (stabilita' prima di tutto). Non solleva
        ModelUnavailable se l'esperto e' utilizzabile adesso."""
        spec = self._spec(name)
        status = await self.probe(name)

        if not status.healthy:
            raise ModelUnavailable(name, "servizio non raggiungibile", status.last_error or "")
        if not spec.installed:
            raise ModelUnavailable(
                name,
                "modello non installato sulla Jetson",
                "nessun download effettuato: vedi AUDIT_REPORT §8",
            )
        if spec.role in ("completion", "image") and spec.model_id and not status.matches:
            raise ModelUnavailable(
                name,
                "modello richiesto non caricato sul server",
                f"atteso={spec.model_id} serviti={status.served_models}",
            )
        ok, reasons = self.monitor.guard()
        if not ok:
            await self.bus.publish("resource_warning", None, expert=name, reasons=reasons)
            raise ModelUnavailable(name, "risorse insufficienti", "; ".join(reasons))

        semaphore = self._semaphores.setdefault(name, asyncio.Semaphore(max(1, spec.max_concurrency)))
        if self._in_flight.get(name, 0) >= max(1, spec.max_concurrency):
            raise ModelUnavailable(name, "esperto occupato", "semaforo esaurito")
        host_lock: asyncio.Lock | None = None
        if spec.role in ("completion", "image"):
            # Su un host che serve un solo modello generativo per volta (llama.cpp
            # diretto o llama-swap) due esperti non possono sovrapporsi. Il lock e'
            # chiave su base_url: un processo separato su un'altra porta (sd-server,
            # 8083) ha un lock proprio e NON si frappone a llama-swap (8080).
            host_lock = self._host_locks.setdefault(spec.base_url.rstrip("/"), asyncio.Lock())
            try:
                await asyncio.wait_for(host_lock.acquire(), timeout=self.settings.admission_wait_s)
            except asyncio.TimeoutError:
                raise ModelUnavailable(
                    name, "host expert occupato", "un altro modello generativo e' in uso su questo host"
                )
        try:
            await asyncio.wait_for(
                semaphore.acquire(), timeout=self.settings.admission_wait_s
            )
        except asyncio.TimeoutError:
            if host_lock is not None:
                host_lock.release()
            raise ModelUnavailable(name, "esperto occupato", "semaforo esaurito")
        self._held[name] = [semaphore, host_lock]
        self._in_flight[name] = self._in_flight.get(name, 0) + 1
        return spec

    def release(self, name: str) -> None:
        self._in_flight[name] = max(0, self._in_flight.get(name, 1) - 1)
        held = self._held.pop(name, None)
        if held:
            semaphore, host_lock = held
            try:
                semaphore.release()
            except ValueError:
                log.warning("release() su semaforo non acquisito per %s", name)
            if host_lock is not None:
                try:
                    host_lock.release()
                except RuntimeError:
                    log.warning("release() su lock non acquisita per %s", name)
            return
        semaphore = self._semaphores.get(name)
        if semaphore is not None:
            try:
                semaphore.release()
            except ValueError:
                log.warning("release() su semaforo non acquisito per %s", name)
