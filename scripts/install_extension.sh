#!/usr/bin/env bash
# Installa kovara-extension nelle estensioni scoperte da Pi Agent.
# Operazione reversibile: crea soltanto ~/.pi/agent/extensions/kovara-extension
# (per rimuoverla: scripts/uninstall_extension.sh).
set -euo pipefail

PROGETTO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${HOME}/.pi/agent/extensions/kovara-extension"

mkdir -p "${DEST}"
# Copio solo index.ts: la scoperta di Pi accetta index.ts OPPURE package.json
# con campo pi.extensions; copiare entrambi rischierebbe un doppio caricamento.
cp "${PROGETTO}/extension/kovara-extension/index.ts" "${DEST}/index.ts"

echo "kovara-extension installata in ${DEST}"
echo "Chiave: KOVARA_API_KEY esportata, oppure file di sessione 0600 creato da scripts/pi_session_key.py create."
echo "Verifica rapida: pi -e ${DEST}/index.ts"
