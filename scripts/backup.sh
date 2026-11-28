#!/usr/bin/env bash
# Snapshot KOVARA prima di modifiche importanti (master plan §17).
# Produce due artefatti distincti (tar.gz non può essere aggiornato dopo la
# compressione):
#   ~/KOVARA-backups/kovara-<stamp>.tar.gz   codice + configurazione + documentazione
#   ~/KOVARA-backups/kovara-<stamp>.db       copia coerente del database (sqlite3 .backup)
# Non copia modelli GGUF (nessuno presente) e non cancella nulla.
set -euo pipefail

PROGETTO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP_DIR="${KOVARA_BACKUP_DIR:-${HOME}/KOVARA-backups}"
STAMPA="$(date +%Y%m%d-%H%M%S)"
ARCHIVIO="${BACKUP_DIR}/kovara-${STAMPA}.tar.gz"
DB_COPIA="${BACKUP_DIR}/kovara-${STAMPA}.db"

mkdir -p "${BACKUP_DIR}"

tar -czf "${ARCHIVIO}" -C "${PROGETTO}" \
  config docs core extension scripts systemd tests pytest.ini requirements.txt \
  README.md AUDIT_REPORT.md STATO.md masterplan.md
chmod 600 "${ARCHIVIO}"
echo "[backup] creato ${ARCHIVIO} ($(du -h "${ARCHIVIO}" | cut -f1))"
echo "[backup] verifica integrità: $(tar -tzf "${ARCHIVIO}" | wc -l) entry"

if [ -f "${PROGETTO}/data/kovara.db" ]; then
  "${PROGETTO}/.venv/bin/python" - "${PROGETTO}/data/kovara.db" "${DB_COPIA}" <<'PY'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
with sqlite3.connect(src) as s, sqlite3.connect(dst) as d:
    s.backup(d)
print(f"[backup] snapshot database coerente: {dst}")
PY
  chmod 600 "${DB_COPIA}"
  "${PROGETTO}/.venv/bin/python" - "${DB_COPIA}" <<'PY'
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
rows = con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
tasks = con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
print(f"[backup] integrità database: {len(rows)} tabelle, {tasks} task")
con.close()
PY
fi

echo "[backup] nessuna cancellazione eseguita; retention non applicata automaticamente"
