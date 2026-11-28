#!/usr/bin/env bash
# Rotazione pianificata della chiave di sessione Pi + copia sul nodo remoto.
#
# Fa tre cose, in quest'ordine:
#   1) rigenera la chiave 'pi-session' sul nodo Core (revoca la precedente)
#   2) ricopia il file 0600 sul nodo remoto (ssh a chiave: nessuna password)
#   3) verifica reale: contro il Core locale e contro il Core dal nodo remoto
#
# Nessun valore di chiave viene mai stampato: nel log finiscono solo esiti HTTP,
# impronte del digesto e scadenze. Log su data/logs/session-rotation.log (umask 077).
#
# Configurable via environment:
#   KOVARA_KEY_HOURS    durata della chiave in ore (default 48)
#   KOVARA_REMOTE_NODE  utente@host del nodo remoto (default marco@192.168.1.23)
#   KOVARA_REMOTE_FILE  percorso remoto della chiave (default KOVARA/data/kovara-session.key)
#   KOVARA_CORE_URL     URL del Core usata per la verifica remota (default https://192.168.1.16:8082)
set -euo pipefail
umask 077

PROGETTO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${PROGETTO}/.venv/bin/python"
SESSION_KEY="${PROGETTO}/data/kovara-session.key"
LOG_DIR="${PROGETTO}/data/logs"
LOG="${LOG_DIR}/session-rotation.log"

VITA_H="${KOVARA_KEY_HOURS:-48}"
REMOTO="${KOVARA_REMOTE_NODE:-marco@192.168.1.23}"
REMOTO_FILE="${KOVARA_REMOTE_FILE:-KOVARA/data/kovara-session.key}"
CORE_URL="${KOVARA_CORE_URL:-https://192.168.1.16:8082}"

mkdir -p "${LOG_DIR}"
ts() { date '+%Y-%m-%d %H:%M:%S'; }

{
  echo "=== [$(ts)] rotazione chiave di sessione (validita' ${VITA_H} h) ==="

  "${PY}" "${PROGETTO}/scripts/pi_session_key.py" create --hours "${VITA_H}"

  if [ ! -f "${SESSION_KEY}" ]; then
    echo "[$(ts)] ERRORE: ${SESSION_KEY} assente dopo la creazione"
    exit 1
  fi
  chmod 600 "${SESSION_KEY}"

  echo "--- copia sul nodo remoto ${REMOTO} ---"
  timeout 60 scp -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new \
    "${SESSION_KEY}" "${REMOTO}:${REMOTO_FILE}"
  timeout 30 ssh -o BatchMode=yes -o ConnectTimeout=10 "${REMOTO}" \
    "chmod 600 ${REMOTO_FILE}; stat -c '%n permessi=%a dimensione=%s modificato=%y' ${REMOTO_FILE}"

  echo "--- verifica locale contro il Core ---"
  "${PY}" "${PROGETTO}/scripts/pi_session_key.py" check

  echo "--- verifica dal nodo remoto (stessa chiave, client remoto) ---"
  timeout 40 ssh -o BatchMode=yes -o ConnectTimeout=10 "${REMOTO}" \
    "CORE_URL='${CORE_URL}' REMOTE_FILE='${REMOTO_FILE}' python3 - <<'PYEOF'
import json, os, ssl, urllib.request, pathlib
base = os.environ[\"CORE_URL\"]
keyfile = pathlib.Path.home() / os.environ[\"REMOTE_FILE\"]
key = keyfile.read_text().strip()
ca = pathlib.Path.home() / \"KOVARA/data/tls/kovara-lan.crt\"
ctx = ssl.create_default_context(cafile=str(ca))
esiti = []
for path in (\"/experts\", \"/memory/stats\"):
    req = urllib.request.Request(base + path, headers={\"X-API-Key\": key})
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=20) as r:
            esiti.append(f\"{path} -> {r.status}\")
    except urllib.error.HTTPError as exc:
        motivo = \"\"
        try:
            motivo = json.loads(exc.read().decode()).get(\"detail\", \"\")
        except Exception:
            pass
        esiti.append(f\"{path} -> {exc.code} {motivo}\")
    except Exception as exc:
        esiti.append(f\"{path} -> ERRORE {type(exc).__name__}\")
print(\"    remote:\", \" | \".join(esiti))
PYEOF"

  echo "[$(ts)] rotazione completata"
} >> "${LOG}" 2>&1
