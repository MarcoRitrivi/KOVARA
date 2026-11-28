#!/usr/bin/env bash
# Avvio manuale (non systemd) del KOVARA Core in primo piano.
set -euo pipefail

PROGETTO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${PROGETTO}"

if [ ! -x ".venv/bin/uvicorn" ]; then
  echo "venv mancante: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi

# Decisione operatore 2026-11-24: esposizione sulla LAN privata.
# Per tornare al solo localhost: KOVARA_HOST=127.0.0.1 scripts/run_core.sh
exec .venv/bin/uvicorn core.api:app \
  --host "${KOVARA_HOST:-0.0.0.0}" \
  --port "${KOVARA_PORT:-8082}"
