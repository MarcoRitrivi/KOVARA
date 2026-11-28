"""API FastAPI del KOVARA Core (master plan §10.1, §10.3).

Ascolta su 127.0.0.1:8082 per default: nessuna esposizione Internet e nessuna
nuova superficie LAN. Host e porta sono configurabili via env (KOVARA_HOST /
KOVARA_PORT) se serve, ma la scelta di default resta locale.

Autenticazione: header X-API-Key. /health resta pubblico per permettere il
monitoraggio; tutte le altre rotte richiedono una chiave valida. I tentativi
falliti sono limitati (AuthThrottle).

FASE 5 (opzione B): la dashboard e' servita dallo stesso processo Core:
- `GET /` pagina statica, `GET /static/...` asset (Chart.js venduto localmente);
- `GET /metrics/...` serie e metriche calcolate dal DB;
- `WS /ws/live` con autenticazione nel **primo frame** (la API key non finisce
  nell'URL, quindi non finisce negli access log).

JWT e HTTPS/WSS: implementati dal 2026-11-25 (criterio 12), attivabili con
`KOVARA_JWT_ENABLED` e `KOVARA_TLS_ENABLED` + `scripts/make_tls_cert.py`. Il certificato e'
autoprodotto per la LAN privata: il trust va configurato a mano sul client (limite dichiarato).
Le API key restano il metodo degli strumenti locali (estensione Pi, script).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .auth_jwt import RevocationList, issue_session, load_or_create_secret, verify_session
from .config import Settings
from .dashboard import MAX_CLIENTS, MAX_QUEUE, DashboardHub, DashboardSession, json_loads
from .db import Database
from .events import EventBus
from .experts import ExpertClient
from .images import ImageError, describe_image
from .logging_setup import setup_logging
from .memory import MemoryStore
from .metrics import MetricsCollector
from .model_manager import ModelManager
from .queue import SmartQueue
from .resources import ResourceMonitor
from .router import Router, max_tokens_for_kind
from .security import AuthThrottle, classify_key_rejection, list_keys, verify_api_key
from .web import STATIC_DIR, load_page, static_info

log = logging.getLogger("kovara.api")

KINDS = Literal["code", "general", "vision", "web", "ocr", "embeddings", "image"]


class RouterPreviewIn(BaseModel):
    kind: KINDS = "general"
    expert: str | None = None
    requires_image: bool = False


class TaskIn(BaseModel):
    kind: KINDS = "general"
    prompt: str = Field(min_length=1, max_length=20000)
    system: str | None = None
    expert: str | None = None
    priority: int = Field(default=5, ge=1, le=9)
    # Default None: quando il client non lo dichiara decide il Core in base al kind
    # (router.KIND_MAX_TOKENS). Misurato: 'web' sotto 1200 token consegna content vuoto.
    max_tokens: int | None = Field(default=None, ge=1, le=8192)
    temperature: float = Field(default=0.2, ge=0.0, le=1.5)
    dedupe_key: str | None = None
    # Strumenti esposti all'esperto (formato OpenAI). Se vuoto, la chiamata parte
    # senza tools.
    tools: list[dict[str, Any]] | None = None
    # Immagine per Vision/OCR: percorso di un file (letto dal Core all'esecuzione)
    # oppure base64/data URL quando non esiste un file condiviso.
    image_path: str | None = None
    image_b64: str | None = Field(default=None, max_length=12_000_000)
    # Parametri di generazione (kind="image", esperto sd-server). Validi solo per
    # quel kind: un value fuori scala viene rifiutato qui, non passatto al server.
    negative_prompt: str | None = Field(default=None, max_length=2000)
    steps: int | None = Field(default=None, ge=1, le=150)
    cfg_scale: float | None = Field(default=None, ge=0.0, le=30.0)
    width: int | None = Field(default=None, ge=64, le=2048)
    height: int | None = Field(default=None, ge=64, le=2048)
    seed: int | None = Field(default=None, ge=-1, le=2_147_483_647)
    count: int | None = Field(default=None, ge=1, le=4)


class MemoryDocumentIn(BaseModel):
    source: str = Field(min_length=1, max_length=300, description="Provenienza del documento (file, nota, ids)")
    text: str = Field(min_length=1, max_length=200_000)
    kind: Literal["auto", "markdown", "code", "plain"] = "auto"
    max_chars: int = Field(default=1200, ge=200, le=6000)


class LoginIn(BaseModel):
    api_key: str = Field(min_length=8, max_length=200, description="API key KOVARA (da data/api_keys.json)")


class CoreRuntime:
    def __init__(self, settings: Settings, transport: Any | None = None) -> None:
        # transport: permette di iniettare un transport httpx nei test.
        self.settings = settings
        self.transport = transport
        self.started_at = time.time()
        self.db = Database(settings.db_path)
        self.bus: EventBus | None = None
        self.client: ExpertClient | None = None
        self.monitor: ResourceMonitor | None = None
        self.manager: ModelManager | None = None
        self.router: Router | None = None
        self.queue: SmartQueue | None = None
        self.throttle: AuthThrottle | None = None
        self.memory: MemoryStore | None = None
        self.hub: DashboardHub | None = None
        self.metrics: MetricsCollector | None = None
        # Sessioni dashboard (JWT): il secret di firma e' un file 0600, le revoche stanno in memoria.
        self.jwt_secret: str = ""
        self.jwt_revoked: RevocationList = RevocationList()

    async def startup(self) -> None:
        self.settings.ensure_dirs()
        setup_logging(self.settings.log_path)
        if not self.settings.experts:
            raise RuntimeError(
                "nessun esperto configurato: creare config/experts.json "
                "(scripts/bootstrap.py ne scrive una copia sicura)"
            )
        await self.db.open()
        self.bus = EventBus(persist=self.db)
        await self.bus.start()
        self.hub = DashboardHub()
        self.client = ExpertClient(transport=self.transport)
        self.monitor = ResourceMonitor(
            min_free_ram_mb=self.settings.min_free_ram_mb,
            max_used_ram_percent=self.settings.max_used_ram_percent,
            min_free_disk_mb=self.settings.min_free_disk_mb,
            watch_path=self.settings.base_dir,
        )
        self.manager = ModelManager(self.settings, self.db, self.bus, self.client, self.monitor)
        self.router = Router(self.manager)
        self.queue = SmartQueue(self.settings, self.db, self.bus, self.router, self.manager, self.client)
        await self.queue.start()
        self.throttle = AuthThrottle(self.db, self.settings)
        self.memory = MemoryStore(self.db, self.client, self.settings)
        self.memory.bus = self.bus
        # FASE 5: il Core spinge gli eventi alla dashboard (nessun secondo processo)
        self.bus.subscribe("*", self.hub.note_event)
        self.metrics = MetricsCollector(self.db, self.monitor, self.settings, self.hub)
        await self.metrics.start()
        self.jwt_secret = load_or_create_secret(self.settings.jwt_secret_path)
        log.info(
            "autenticazione: API key %s, sessioni JWT %s (ttl %ss), trasporto %s",
            "attiva" if self.settings.auth_enabled else "disattivata",
            "attiva" if self.settings.jwt_enabled else "non attiva",
            self.settings.jwt_ttl_s,
            self.settings.scheme.upper(),
        )
        log.info("KOVARA Core %s avviato su %s:%s", __version__, self.settings.host, self.settings.port)

    async def shutdown(self) -> None:
        if self.metrics is not None:
            await self.metrics.stop()
        if self.queue is not None:
            await self.queue.stop()
        if self.bus is not None:
            await self.bus.stop()
        if self.client is not None:
            await self.client.aclose()
        await self.db.close()
        log.info("KOVARA Core fermato")


def create_app(settings: Settings | None = None, runtime: CoreRuntime | None = None) -> FastAPI:
    settings = settings or Settings.load()
    core = runtime or CoreRuntime(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await core.startup()
        app.state.core = core
        yield
        await core.shutdown()

    app = FastAPI(
        title="KOVARA Core",
        version=__version__,
        description="One Core. Many Minds.",
        lifespan=lifespan,
    )

    def openapi_with_api_key() -> dict[str, Any]:
        """Dichiara lo schema X-API-Key cosi' /docs mostra il pulsante Authorize."""
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title, version=app.version, description=app.description, routes=app.routes
        )
        components = schema.setdefault("components", {})
        components["securitySchemes"] = {
            "XApiKey": {"type": "apiKey", "in": "header", "name": "X-API-Key"}
        }
        schema["security"] = [{"XApiKey": []}]
        app.openapi_schema = schema
        return schema

    app.openapi = openapi_with_api_key  # type: ignore[assignment]

    # ---- FASE 5: asset statici (Chart.js venduto localmente, nessuna CDN) ----
    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False, response_class=HTMLResponse)
    async def status_page() -> str:
        """Command Center: pagina statica, nessun dato incorporato."""
        if not core.settings.dashboard_enabled:
            raise HTTPException(status_code=404, detail="dashboard disabilitata")
        try:
            return load_page()
        except FileNotFoundError as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    async def require_key(
        request: Request,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> str:
        if not core.settings.auth_enabled:
            return "anonimo"
        source = request.client.host if request.client else "unknown"

        # 1) sessione JWT (dashboard): Authorization: Bearer <token>
        if core.settings.jwt_enabled and authorization and authorization.lower().startswith("bearer "):
            claims = verify_session(
                authorization[7:].strip(), core.jwt_secret, core.settings.jwt_issuer, core.jwt_revoked
            )
            if claims is not None:
                return f"session:{claims.principal}"
            # nessun ripiego sulla API key: una sessione scaduta deve risultare come tale
            raise HTTPException(status_code=401, detail="sessione JWT scaduta o non valida")

        # 2) API key (client macchina: estensione Pi, script)
        principal = verify_api_key(x_api_key, core.settings.keys_path)
        if principal is None:
            # Il motivo vero della respinta: 'scaduta' e 'sconosciuta' richiedono azioni diverse.
            reason = classify_key_rejection(x_api_key, core.settings.keys_path)
            if core.throttle is not None:
                await core.throttle.record(f"anonymous:{source}", False, source)
                if await core.throttle.is_blocked(f"anonymous:{source}"):
                    raise HTTPException(
                        status_code=429,
                        detail=f"troppi tentativi di autenticazione ({reason})",
                    )
            raise HTTPException(status_code=401, detail=reason)
        if core.throttle is not None:
            await core.throttle.record(f"anonymous:{source}", True, source)
        return principal

    @app.post("/auth/login")
    async def auth_login(body: LoginIn, request: Request) -> dict[str, Any]:
        """Scambia una API key con una sessione JWT breve (default `jwt_ttl_s` = 900 s).

        Route pubblica per necessita': e' il punto in cui la credenziale viene presentata.
        I tentativi falliti passano dal throttle (`login_max_failed_attempts` /
        `login_lockout_seconds`): non esiste un brute force libero del token.
        La risposta non contiene materiale di firma: solo claim, scadenza e impronta.
        """
        if not core.settings.jwt_enabled:
            raise HTTPException(
                status_code=503,
                detail="sessioni JWT non abilitate: impostare KOVARA_JWT_ENABLED=true",
            )
        source = request.client.host if request.client else "unknown"
        throttle_key = f"login:{source}"
        if core.throttle is not None and await core.throttle.is_blocked(throttle_key):
            raise HTTPException(status_code=429, detail="troppi tentativi di accesso")

        principal = verify_api_key(body.api_key, core.settings.keys_path)
        if principal is None:
            if core.throttle is not None:
                await core.throttle.record(throttle_key, False, source)
            log.warning("accesso rifiutato da %s: API key non valida", source)
            raise HTTPException(status_code=401, detail="API key mancante o non valida")
        if core.throttle is not None:
            await core.throttle.record(throttle_key, True, source)

        token, claims = issue_session(
            core.jwt_secret,
            principal,
            ttl_s=core.settings.jwt_ttl_s,
            issuer=core.settings.jwt_issuer,
        )
        log.info("sessione creata per '%s' da %s (jti %s, ttl %ss)",
                 principal, source, claims.jti, core.settings.jwt_ttl_s)
        return {
            "token": token,
            "token_type": "bearer",
            "session": claims.public(),
            "transport": {
                "scheme": core.settings.scheme,
                "websocket": core.settings.ws_scheme,
                "https": core.settings.tls_active,
            },
        }

    @app.post("/auth/logout", dependencies=[Depends(require_key)])
    async def auth_logout(request: Request) -> dict[str, Any]:
        """Revoca la sessione Bearer in uso (jti in lista fino alla scadenza naturale)."""
        header = request.headers.get("authorization") or ""
        if not header.lower().startswith("bearer "):
            return {
                "revoked": False,
                "detail": "nessuna sessione Bearer da revocare: questa richiesta usa una API key",
            }
        claims = verify_session(
            header[7:].strip(), core.jwt_secret, core.settings.jwt_issuer, core.jwt_revoked
        )
        if claims is None:
            raise HTTPException(status_code=400, detail="sessione non valida o gia' scaduta")
        core.jwt_revoked.revoke(claims.jti, claims.expires_at)
        log.info("sessione revocata jti %s (restavano %.0f s)", claims.jti, claims.remaining_s)
        return {"revoked": True, "jti": claims.jti, "revoked_sessions": len(core.jwt_revoked)}

    @app.get("/auth/session", dependencies=[Depends(require_key)])
    async def auth_session(request: Request) -> dict[str, Any]:
        """Dice come e' autenticata la richiesta corrente, senza esporre materiale di firma."""
        header = request.headers.get("authorization") or ""
        if core.settings.jwt_enabled and header.lower().startswith("bearer "):
            claims = verify_session(
                header[7:].strip(), core.jwt_secret, core.settings.jwt_issuer, core.jwt_revoked
            )
            if claims is not None:
                return {"mode": "jwt", "session": claims.public()}
        return {
            "mode": "api_key",
            "detail": "client macchina autenticato con API key: nessuna sessione JWT",
        }

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "uptime_s": round(time.time() - core.started_at, 1),
        }

    @app.get("/status", dependencies=[Depends(require_key)])
    async def status(refresh: bool = False) -> dict[str, Any]:
        assert core.manager and core.monitor and core.queue
        return {
            "health": {
                "status": "ok",
                "version": __version__,
                "uptime_s": round(time.time() - core.started_at, 1),
            },
            "experts": await core.manager.status(refresh=refresh),
            "resources": core.monitor.snapshot().to_dict(),
            "queue": await core.queue.stats(),
        }

    @app.get("/experts", dependencies=[Depends(require_key)])
    async def experts(refresh: bool = False) -> dict[str, Any]:
        assert core.manager
        return {"experts": await core.manager.status(refresh=refresh)}

    @app.get("/resources", dependencies=[Depends(require_key)])
    async def resources() -> dict[str, Any]:
        assert core.monitor
        snap = core.monitor.snapshot()
        ok, reasons = core.monitor.guard(snap)
        return {"snapshot": snap.to_dict(), "admitted": ok, "reasons": reasons}

    # ---------------- metriche e serie (dashboard Fase 5) ----------------

    @app.get("/metrics/series", dependencies=[Depends(require_key)])
    async def metrics_series(
        window_s: float = Query(default=1800.0, ge=30, le=86400),
        points: int | None = Query(default=None, ge=10, le=1000),
    ) -> dict[str, Any]:
        assert core.metrics
        return await core.metrics.resource_series(window_s=window_s, max_points=points)

    @app.get("/metrics/tasks", dependencies=[Depends(require_key)])
    async def metrics_tasks(limit: int = Query(default=100, ge=1, le=1000)) -> dict[str, Any]:
        assert core.metrics
        return await core.metrics.task_series(limit=limit)

    @app.get("/metrics/summary", dependencies=[Depends(require_key)])
    async def metrics_summary() -> dict[str, Any]:
        assert core.metrics
        return await core.metrics.summary()

    @app.get("/metrics/benchmarks", dependencies=[Depends(require_key)])
    async def metrics_benchmarks(limit: int = Query(default=6, ge=1, le=20)) -> dict[str, Any]:
        assert core.metrics
        return core.metrics.benchmark_runs(limit=limit)

    @app.get("/metrics/backups", dependencies=[Depends(require_key)])
    async def metrics_backups(limit: int = Query(default=15, ge=1, le=100)) -> dict[str, Any]:
        assert core.metrics
        return core.metrics.backup_inventory(limit=limit)

    @app.get("/settings", dependencies=[Depends(require_key)])
    async def settings_view() -> dict[str, Any]:
        """Configurazione in sola lettura, redatta: nessun valore di chiave API."""
        s = core.settings
        assert core.hub and core.metrics
        assets = static_info()["files"]
        return {
            "core": {
                "version": __version__,
                "uptime_s": round(time.time() - core.started_at, 1),
                "host": s.host,
                "port": s.port,
                "auth_enabled": s.auth_enabled,
                "worker_count": s.worker_count,
                "max_attempts": s.max_attempts,
                "http_max_concurrency": s.http_max_concurrency,
                "image_max_mb": s.image_max_mb,
                "image_allowed_dirs": s.image_allowed_dirs,
                "db_path": str(s.db_path),
                "log_path": str(s.log_path),
                "transport_encryption": core.settings.tls_active,
                "transport_scheme": core.settings.scheme,
                "websocket_scheme": core.settings.ws_scheme,
                "tls_cert_file": str(core.settings.tls_cert_file) if core.settings.tls_cert_file.exists() else None,
                "tls_self_signed": True if core.settings.tls_active else None,
                "jwt": core.settings.jwt_enabled,
                "jwt_ttl_s": core.settings.jwt_ttl_s,
                "jwt_issuer": core.settings.jwt_issuer,
                "jwt_secret_present": core.settings.jwt_secret_path.exists(),
                "jwt_revoked_sessions": len(core.jwt_revoked),
            },
            "thresholds": {
                "min_free_ram_mb": s.min_free_ram_mb,
                "max_used_ram_percent": s.max_used_ram_percent,
                "min_free_disk_mb": s.min_free_disk_mb,
                "health_cache_ttl_s": s.health_cache_ttl_s,
                "admission_wait_s": s.admission_wait_s,
                "capacity_wait_max_s": s.capacity_wait_max_s,
                "capacity_retry_delay_s": s.capacity_retry_delay_s,
                "max_attempts": s.max_attempts,
            },
            "dashboard": {
                "enabled": s.dashboard_enabled,
                "metrics_enabled": s.metrics_enabled,
                "metrics_interval_s": s.metrics_interval_s,
                "metrics_retention_s": s.metrics_retention_s,
                "metrics_max_points": s.metrics_max_points,
                "ws_auth_timeout_s": s.ws_auth_timeout_s,
                "ws_heartbeat_s": s.ws_heartbeat_s,
                "max_clients": MAX_CLIENTS,
                "max_queue": MAX_QUEUE,
                "chartjs_bytes": assets.get("chart.umd.min.js", {}).get("bytes"),
                "hub": core.hub.stats(),
                "collector": {
                    "ticks": core.metrics._ticks,
                    "samples_written": core.metrics.samples_written,
                    "interval_s": core.metrics.interval_s,
                },
            },
            "experts": [
                {
                    "name": spec.name,
                    "label": spec.label,
                    "role": spec.role,
                    "base_url": spec.base_url,
                    "model_id": spec.model_id,
                    "capabilities": spec.capabilities,
                    "modalities": spec.modalities,
                    "protected": spec.protected,
                    "max_concurrency": spec.max_concurrency,
                    "timeout_s": spec.timeout_s,
                    "installed": spec.installed,
                    "notes": spec.notes,
                }
                for spec in s.experts.values()
            ],
            "keys": {
                "count": len(list_keys(s.keys_path)),
                "note": "valori mai esposti: solo conteggio",
            },
        }

    @app.post("/router/preview", dependencies=[Depends(require_key)])
    async def router_preview(body: RouterPreviewIn) -> dict[str, Any]:
        assert core.router
        return await core.router.preview(body.kind, body.expert, body.requires_image)

    @app.post("/memory/search", dependencies=[Depends(require_key)])
    async def memory_search(query: str = Query(min_length=1), limit: int = Query(default=8, ge=1, le=40)) -> dict[str, Any]:
        """Ricerca ibrida Nomic + FTS5 (Fase 4). Mode dichiara cosa e' stato realmente usato."""
        assert core.memory
        return await core.memory.search(query, limit=limit)

    @app.post("/memory/documents", dependencies=[Depends(require_key)])
    async def memory_index(body: MemoryDocumentIn) -> dict[str, Any]:
        assert core.memory
        try:
            return await core.memory.index_text(
                source=body.source, text=body.text, kind=body.kind, max_chars=body.max_chars
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/memory/documents", dependencies=[Depends(require_key)])
    async def memory_documents(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        assert core.db
        return {"documents": await core.db.list_memory_documents(limit)}

    @app.get("/memory/stats", dependencies=[Depends(require_key)])
    async def memory_stats() -> dict[str, Any]:
        assert core.memory
        return await core.memory.stats()

    @app.delete("/memory/documents/{doc_id}", dependencies=[Depends(require_key)])
    async def memory_delete(doc_id: str) -> dict[str, Any]:
        assert core.db
        removed = await core.db.delete_memory_document(doc_id)
        if removed["chunks"] == 0:
            raise HTTPException(status_code=404, detail="documento non trovato")
        return {"deleted": doc_id, **removed}

    @app.post("/tasks", dependencies=[Depends(require_key)])
    async def create_task(body: TaskIn) -> dict[str, Any]:
        assert core.queue
        payload: dict[str, Any] = {
            "prompt": body.prompt,
            "system": body.system,
            "max_tokens": body.max_tokens or max_tokens_for_kind(body.kind),
            "temperature": body.temperature,
            "tools": body.tools,
        }
        # Immagine: validata qui (percorso consentito, formato reale, dimensione),
        # salvata come descrittore: in coda finisce il percorso, non il base64.
        if body.image_path or body.image_b64:
            try:
                payload["image"] = describe_image(
                    image_path=body.image_path,
                    image_b64=body.image_b64,
                    base_dir=core.settings.base_dir,
                    extra_dirs=core.settings.image_allowed_dirs,
                    max_bytes=core.settings.image_max_mb * 1024 * 1024,
                )
            except ImageError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        # Parametri di generazione: finiscono nel payload solo se dichiarati,
        # cosi' un task text-to-image senza opzioni usa i default del Core.
        for key in ("negative_prompt", "steps", "cfg_scale", "width", "height", "seed", "count"):
            value = getattr(body, key)
            if value is not None:
                payload[key] = value
        task, created = await core.queue.enqueue(
            body.kind, payload, priority=body.priority, requested_expert=body.expert,
            dedupe_key=body.dedupe_key,
        )
        return {"task": task.to_dict(), "created": created}

    @app.get("/tasks", dependencies=[Depends(require_key)])
    async def tasks(
        status_filter: str | None = Query(default=None, alias="status"), limit: int = 50
    ) -> dict[str, Any]:
        rows = await core.db.list_tasks(status_filter, limit)
        return {"tasks": [t.to_dict() for t in rows]}

    @app.get("/tasks/{task_id}", dependencies=[Depends(require_key)])
    async def task(task_id: str) -> dict[str, Any]:
        found = await core.db.get_task(task_id)
        if found is None:
            raise HTTPException(status_code=404, detail="task non trovato")
        return {"task": found.to_dict()}

    @app.post("/tasks/{task_id}/{action}", dependencies=[Depends(require_key)])
    async def task_action(task_id: str, action: Literal["pause", "resume", "cancel"]) -> dict[str, Any]:
        assert core.queue
        handler = {"pause": core.queue.pause, "resume": core.queue.resume, "cancel": core.queue.cancel}[action]
        updated = await handler(task_id)
        if updated is None:
            raise HTTPException(status_code=409, detail=f"azione {action} non applicabile a {task_id}")
        return {"task": updated.to_dict()}

    @app.get("/events", dependencies=[Depends(require_key)])
    async def events(
        limit: int = 100,
        since: float | None = None,
        event_type: str | None = None,
    ) -> dict[str, Any]:
        return {"events": await core.db.list_events(limit=limit, since=since, event_type=event_type)}

    @app.get("/keys", dependencies=[Depends(require_key)])
    async def keys() -> dict[str, Any]:
        """Solo metadati: mai i valori delle chiavi."""
        return {"keys": list_keys(core.settings.keys_path)}

    async def dashboard_snapshot() -> dict[str, Any]:
        assert core.queue and core.manager and core.metrics and core.hub
        return {
            "status": {
                "health": {
                    "status": "ok",
                    "version": __version__,
                    "uptime_s": round(time.time() - core.started_at, 1),
                },
                "experts": await core.manager.status(),
                "queue": await core.queue.stats(),
            },
            "summary": await core.metrics.summary(),
            "series": await core.metrics.resource_series(window_s=1800.0),
            "hub": core.hub.stats(),
        }

    @app.websocket("/ws/live")
    async def ws_live(websocket: WebSocket) -> None:
        """Canale live della dashboard (FASE 5).

        Autenticazione nel **primo frame**:
        `{"action":"auth","api_key":"..."}` (client con API key) oppure
        `{"action":"auth","token":"<jwt>"}` (sessione dashboard).
        La credenziale non passa dall'URL (niente chiavi negli access log) e non viene
        conservata: viene verificata e basta.
        """
        if core.hub is None or core.metrics is None:
            await websocket.close(code=4403)
            return
        if not core.settings.dashboard_enabled:
            await websocket.close(code=4403)
            return

        await websocket.accept()
        source = websocket.client.host if websocket.client else "unknown"
        session: DashboardSession | None = None
        try:
            # 1) handshake di autenticazione (con scadenza: niente connenze passive)
            try:
                message = await asyncio.wait_for(
                    websocket.receive(), timeout=core.settings.ws_auth_timeout_s
                )
            except asyncio.TimeoutError:
                log.warning("dashboard: nessuna autenticazione entro %ss da %s",
                            core.settings.ws_auth_timeout_s, source)
                await websocket.close(code=4408)
                return

            if message.get("type") != "websocket.receive":
                await websocket.close(code=4400)
                return
            try:
                first = json_loads(message.get("text") or message.get("bytes") or "")
            except ValueError:
                await websocket.send_json({"type": "auth_error", "detail": "primo frame non JSON"})
                await websocket.close(code=4400)
                return

            api_key = first.get("api_key") if isinstance(first, dict) else None
            token = first.get("token") if isinstance(first, dict) else None
            if core.settings.auth_enabled:
                principal: str | None = None
                if token and core.settings.jwt_enabled:
                    claims = verify_session(
                        str(token), core.jwt_secret, core.settings.jwt_issuer, core.jwt_revoked
                    )
                    if claims is not None:
                        principal = f"session:{claims.principal}"
                if principal is None:
                    principal = verify_api_key(api_key, core.settings.keys_path)
            else:
                principal = "anonimo"
            if principal is None:
                if core.throttle is not None:
                    await core.throttle.record(f"ws:{source}", False, source)
                log.warning("dashboard: autenticazione WebSocket rifiutata da %s", source)
                await websocket.send_json({"type": "auth_error", "detail": "API key mancante o non valida"})
                await websocket.close(code=4401)
                return
            if core.throttle is not None:
                await core.throttle.record(f"ws:{source}", True, source)

            # 2) sessione con coda in uscita limitata e un solo scrivente
            session = DashboardSession(websocket, core.hub, core.settings, principal, source)
            try:
                attached = await session.start()
            except RuntimeError as exc:  # massimo di connessioni live raggiunto
                await websocket.send_json({"type": "closed", "reason": str(exc)})
                await websocket.close(code=4402)
                return

            await session.send({"type": "welcome", "principal": principal,
                                "client_id": attached["client_id"],
                                "heartbeat_s": core.settings.ws_heartbeat_s,
                                "hub": attached["hub"]})
            await session.send({"type": "snapshot", "data": await dashboard_snapshot()})

            # 3) servono le richieste del client fino alla chiusura
            await session.serve_requests(dashboard_snapshot)

            errors = [t.exception() for t in session._tasks if t.done() and t.exception()]
            for error in errors:
                log.warning("dashboard: task sessione fallito: %s", error)
        except (WebSocketDisconnect, RuntimeError) as exc:
            log.info("dashboard: connessione interrotta (%s)", exc)
        except Exception as exc:  # noqa: BLE001
            log.exception("dashboard: errore WebSocket: %s", exc)
        finally:
            if session is not None:
                summary = " ".join(f"{k}={v}" for k, v in session.stats().items())
                log.info("dashboard: sessione chiusa %s", summary)
                await session.close()


    @app.exception_handler(RuntimeError)
    async def runtime_error(_request: Request, exc: RuntimeError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"error": str(exc)})

    app.state.core = core
    return app


app = create_app()
