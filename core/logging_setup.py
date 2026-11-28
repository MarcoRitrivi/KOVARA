""" logging KOVARA: file rotante + redazione obbligatoria dei segreti.

Regola del master plan §18: mai registrare password, token, API key o
dati sensibili nei log.
La redazione è applicata a livello di filtro, quindi vale per ogni handler.
"""

from __future__ import annotations

import logging
import logging.handlers
import re
from pathlib import Path

SECRET_PATTERNS = [
    re.compile(r"(?i)\b(api[_-]?key|authorization|bearer|password|passwd|secret|token)\b\s*[:=]\s*\S+"),
    re.compile(r"(?i)\b(sk|pk)[_-][A-Za-z0-9]{8,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{6,}"),
    # forma JWT (header.payload.signature): un token non etichettato non deve passare
    re.compile(r"\beyJ[A-Za-z0-9_\-]{6,}\.[A-Za-z0-9_\-]{6,}\.[A-Za-z0-9_\-]{6,}\b"),
    # percorso del secret di firma e dei materiali TLS: non sono segreti in se', ma la loro
    # presenza in un log indica che qualcosa sta stampando materiale sensibile
    re.compile(r"(?i)\b(jwt\.secret|kovara-lan\.key)\b"),
]

_REDACTED = "***REDATTO***"


def redact(text: str) -> str:
    out = text
    for pattern in SECRET_PATTERNS:
        out = pattern.sub(lambda m: m.group(0).split("=")[0].split(":")[0] + ": " + _REDACTED, out)
    return out


def redact_error(exc: BaseException) -> str:
    return redact(f"{type(exc).__name__}: {exc}")


class RedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(str(record.msg))
        if record.args:
            record.args = tuple(redact(str(a)) if isinstance(a, str) else a for a in record.args)
        return True


def setup_logging(log_path: Path, level: int = logging.INFO) -> logging.Logger:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("kovara")
    root.setLevel(level)
    root.propagate = False
    if root.handlers:
        return root

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.handlers.RotatingFileHandler(
        log_path, maxBytes=8_000_000, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    file_handler.addFilter(RedactionFilter())

    console = logging.StreamHandler()
    console.setFormatter(fmt)
    console.addFilter(RedactionFilter())

    root.addHandler(file_handler)
    root.addHandler(console)
    logging.getLogger("httpx").addFilter(RedactionFilter())
    logging.getLogger("uvicorn.access").addFilter(RedactionFilter())
    return root
