"""KOVARA Core — fondamento (FASE 1).

Moduli:
    config        impostazioni operative (nessun segreto nel codice)
    db            SQLite WAL, percorso di scrittura coordinato
    events        Event Bus asyncio
    logging_setup logging con redazione dei segreti
    security      API key, rate limit, redazione
    resources     Resource Monitor (psutil)
    experts       client verso gli esperti (llama.cpp / Nomic)
    model_manager stato modelli, gate di ammissione, protezione Nomic
    toolcall      parser di tool call XML (MiniCPM) in chiamate strutturate
    router        selezione esperto + fallback
    queue         Smart Queue persistente
    api           FastAPI
"""

__version__ = "0.1.0"
