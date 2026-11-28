"""Vista web del KOVARA Core (FASE 5, opzione B).

La pagina e' **statica**: non contiene dati. I dati arrivano solo dopo che
l'operatore inserisce la API key, che resta in `sessionStorage` del browser e viene
usata per:
- WebSocket `/ws/live` (autenticazione nel primo frame, mai nell'URL: la chiave non
  finisce negli access log);
- chiamate REST verso le rotte protette.

Deviazione dal master plan dichiarata in STATO.md: il piano prevedeva Django +
templates. La dashboard gira invece dentro il processo Core (Chart.js venduto
localmente in `core/static/`), perche' su questo host la RAM libera misurata rende
un secondo processo residente il rischio principale. Nessun framework frontend.

Nessun dato sensibile nella pagina: nessuna chiave, nessun path dei segreti.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

STATIC_DIR = Path(__file__).resolve().parent / "static"
DASHBOARD_FILE = "dashboard.html"
CHARTJS_FILE = "chart.umd.min.js"

_cache: dict[str, tuple[float, int, str]] = {}


def load_page(name: str = DASHBOARD_FILE) -> str:
    """Legge il file statico e lo tiene in memoria (rilegge solo se cambia)."""
    path = STATIC_DIR / name
    if not path.is_file():
        raise FileNotFoundError(f"pagina statica mancante: {path}")
    stat = path.stat()
    stamp = (stat.st_mtime, stat.st_size)
    cached = _cache.get(name)
    if cached and cached[0] == stamp[0] and cached[1] == stamp[1]:
        return cached[2]
    text = path.read_text(encoding="utf-8")
    _cache[name] = (stamp[0], stamp[1], text)
    return text


def static_info() -> dict[str, Any]:
    """Metadati degli asset serviti (versione Chart.js inclusa per verifica)."""
    out: dict[str, Any] = {"static_dir": str(STATIC_DIR), "files": {}}
    for name in (DASHBOARD_FILE, CHARTJS_FILE, "NOTICE-chartjs.md"):
        path = STATIC_DIR / name
        if path.is_file():
            stat = path.stat()
            out["files"][name] = {"bytes": stat.st_size, "modified_at": stat.st_mtime}
    return out
