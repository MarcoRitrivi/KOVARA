"""Impostazioni KOVARA Core.

I segreti NON sono qui. Le API key risiedono in data/api_keys.json (0600),
creato da scripts/bootstrap.py. Questo file può essere versionato con git.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class ExpertSpec(BaseModel):
    """Descrizione di un esperto. Nessun valore di chiave API: solo il nome
    della variabile d'ambiente, se necessaria."""

    name: str
    label: str
    base_url: str
    model_id: str | None = None
    # completion = llama.cpp/llama-swap (/v1/chat/completions)
    # embeddings = Nomic (/embedding)
    # image      = stable-diffusion.cpp sd-server (/sdapi/v1/txt2img)
    role: str = "completion"  # completion | embeddings | image
    capabilities: list[str] = Field(default_factory=list)
    # Modalita' accettate dal modello: "text", "image". Un task con immagine non
    # puo' finire su un esperto testuale (sarebbe una risposta inutile).
    modalities: list[str] = Field(default_factory=lambda: ["text"])
    protected: bool = False
    max_concurrency: int = 1
    timeout_s: float = 120.0
    installed: bool = False
    api_key_env: str | None = None
    notes: str = ""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="KOVARA_",
        env_file=str(BASE_DIR / "config" / ".env.local"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Core ---
    host: str = "127.0.0.1"
    port: int = 8082
    base_dir: Path = BASE_DIR

    # --- Persistenza ---
    db_path: Path = BASE_DIR / "data" / "kovara.db"
    keys_path: Path = BASE_DIR / "data" / "api_keys.json"
    log_path: Path = BASE_DIR / "data" / "logs" / "kovara.log"
    experts_config: Path = BASE_DIR / "config" / "experts.json"

    # --- Coda ---
    worker_count: int = 2
    max_attempts: int = 3
    queue_wake_timeout_s: float = 2.0
    http_max_concurrency: int = 4
    # Contesa di capacita' (esperto/host gia' occupato): il task resta in coda senza consumare
    # tentativi fino a questo limite, poi fallisce con motivo dichiarato.
    capacity_wait_max_s: float = 600.0
    capacity_retry_delay_s: float = 0.5

    # --- Resource guard (priorità: stabilità, qualità, velocità) ---
    min_free_ram_mb: int = 220
    max_used_ram_percent: float = 88.0
    min_free_disk_mb: int = 800
    health_cache_ttl_s: float = 20.0
    # Attesa di ammissione corta per scelta misurata (2026-11-25): con 5 s un task gia' claimato
    # restava in attesa sul lock di host e lo otteneva PRIMA di un task piu' prioritario ancora
    # in coda (inversione di priorita' osservata nel test di carico). Aspettando poco il task
    # torna in coda e la coda riesce in base alla priorita'.
    admission_wait_s: float = 0.5

    # --- Sicurezza ---
    auth_enabled: bool = True
    login_max_failed_attempts: int = 5
    login_lockout_seconds: int = 600

    # --- Sessioni dashboard (JWT, criterio 12) ---
    # jwt_enabled=False finche' il certificato e le prove HTTPS non sono a posto: cosi' il
    # Core resta utilizzabile dagli strumenti mentre la dashboard passa a Bearer.
    jwt_enabled: bool = False
    jwt_ttl_s: int = 900
    jwt_issuer: str = "kovara-core"
    jwt_secret_path: Path = BASE_DIR / "data" / "jwt.secret"

    # --- TLS (HTTPS/WSS, criterio 12) ---
    # Certificato autoprodotto per LAN privata: il trust va configurato a mano sul client.
    tls_enabled: bool = False
    tls_cert_file: Path = BASE_DIR / "data" / "tls" / "kovara-lan.crt"
    tls_key_file: Path = BASE_DIR / "data" / "tls" / "kovara-lan.key"

    # --- Dashboard e metriche (FASE 5, opzione B: nessun secondo processo) ---
    dashboard_enabled: bool = True
    metrics_enabled: bool = True
    metrics_interval_s: float = 10.0
    metrics_retention_s: int = 86400
    metrics_max_points: int = 720
    ws_auth_timeout_s: float = 10.0
    ws_heartbeat_s: float = 30.0
    backup_dir: Path = Path.home() / "KOVARA-backups"

    # --- Immagini (esperti Vision/OCR) ---
    image_max_mb: int = 8
    # Cartelle extra (oltre base_dir) da cui il Core puo' leggere un'immagine.
    image_allowed_dirs: list[str] = Field(default_factory=list)

    # --- Generazione immagini (esperto 'image', sd-server sulla Jetson) ---
    # Il Core scrive SOLO in image_gen_dir: i PNG generati sono file su disco,
    # nel risultato del task finiscono percorso + sha256 + dimensione, mai base64.
    image_gen_dir: Path = BASE_DIR / "data" / "generated"
    image_gen_max_mb: int = 20
    image_gen_default_width: int = 512
    image_gen_default_height: int = 512
    image_gen_default_steps: int = 20
    image_gen_default_cfg: float = 6.0

    # --- Esperti (definizioni di default; lette da config/experts.json) ---
    experts: dict[str, ExpertSpec] = Field(default_factory=dict)

    def model_post_init(self, __context: Any) -> None:
        """I percorsi di secret e TLS derivano da `base_dir` quando non sono stati detti.

        Perche': un `Settings` con `base_dir` temporanea (test, DB temporanei) non deve scrivere
        il secret JWT o un certificato dentro il `data/` reale. Se una variabile d'ambiente o un
        argomento esplicito ha gia' fissato il percorso, quello resta.
        """
        given = set(self.model_fields_set)
        if "jwt_secret_path" not in given:
            self.jwt_secret_path = self.base_dir / "data" / "jwt.secret"
        if "tls_cert_file" not in given:
            self.tls_cert_file = self.base_dir / "data" / "tls" / "kovara-lan.crt"
        if "tls_key_file" not in given:
            self.tls_key_file = self.base_dir / "data" / "tls" / "kovara-lan.key"
        if "image_gen_dir" not in given:
            self.image_gen_dir = self.base_dir / "data" / "generated"

    @classmethod
    def load(cls) -> "Settings":
        settings = cls()
        path = settings.experts_config
        if path.exists():
            raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            specs = {}
            for name, data in raw.items():
                data = dict(data)
                data.setdefault("name", name)
                specs[name] = ExpertSpec(**data)
            settings.experts = specs
        return settings

    def ensure_dirs(self) -> None:
        for p in (self.db_path.parent, self.keys_path.parent, self.log_path.parent):
            p.mkdir(parents=True, exist_ok=True)

    # --- Comodi per client e launcher (un'unica fonte di vero sul trasporto) ---

    @property
    def tls_active(self) -> bool:
        """True solo se TLS e' abilitato E i due file esistono davvero."""
        return bool(self.tls_enabled and self.tls_cert_file.exists() and self.tls_key_file.exists())

    @property
    def scheme(self) -> str:
        return "https" if self.tls_active else "http"

    @property
    def ws_scheme(self) -> str:
        return "wss" if self.tls_active else "ws"

    def base_url(self, host: str | None = None) -> str:
        return f"{self.scheme}://{host or self.host}:{self.port}"

    def tls_ca_file(self) -> Path | None:
        """Percorso del certificato da dare come CA ai client (self-signed)."""
        return self.tls_cert_file if self.tls_cert_file.exists() else None

    @property
    def client_host(self) -> str:
        """Host da usare come client: `0.0.0.0` e' un indirizzo di ascolto, non di connessione."""
        return "127.0.0.1" if self.host in ("0.0.0.0", "::", "") else self.host

    def client_targets(self) -> list[tuple[str, str | bool]]:
        """Coppie `(base_url, verify)` provate dai client locali, nell'ordine piu' sicuro.

        Perche': uno script lanciato a mano o `core_ctl.py` non ereditano le `Environment` del
        service systemd (`KOVARA_TLS_ENABLED` vive nell'unita'). Il segnale usabile da un client
        e' il certificato: se `data/tls/kovara-lan.crt` esiste, prima si prova https con quel
        file come CA, poi si ripiega su http. Se il Core e' in https ma il certificato locale
        non c'e', il fallimento https + il fallimento http dicono gia' cosa non torna.
        """
        targets: list[tuple[str, str | bool]] = []
        if self.tls_cert_file.exists():
            targets.append((f"https://{self.client_host}:{self.port}", str(self.tls_cert_file)))
        targets.append((f"http://{self.client_host}:{self.port}", True))
        return targets
