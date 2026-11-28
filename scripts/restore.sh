#!/usr/bin/env bash
# Restore assistito di uno snapshot KOVARA (master plan §17).
# Senza --force estrae in una cartella di verifica: nessuna sovrascrittura.
set -euo pipefail

usage() {
  echo "uso: scripts/restore.sh ~/KOVARA-backups/kovara-<stamp>.tar.gz [--force]"
  echo "  con --force ripristina anche il database se esiste il .db dello stesso stamp"
}

[ $# -ge 1 ] || { usage; exit 1; }
ARCHIVIO="$1"
FORCE="${2:-}"
PROGETTO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

[ -f "${ARCHIVIO}" ] || { echo "[restore] archivio non trovato: ${ARCHIVIO}" >&2; exit 1; }
tar -tzf "${ARCHIVIO}" >/dev/null || { echo "[restore] archivio corrotto" >&2; exit 1; }

STAMP="$(basename "${ARCHIVIO}" .tar.gz)"
DB_CANDIDATE="$(dirname "${ARCHIVIO}")/${STAMP}.db"
[ -f "${DB_CANDIDATE}" ] || DB_CANDIDATE=""

if [ "${FORCE}" != "--force" ]; then
  DEST="${PROGETTO}/.restore-${STAMP}"
  mkdir -p "${DEST}"
  tar -xzf "${ARCHIVIO}" -C "${DEST}"
  echo "[restore] estratto in ${DEST} (nessuna sovrascrittura)"
  echo "[restore] confronta il contenuto, poi rilancia con --force"
  exit 0
fi

tar -xzf "${ARCHIVIO}" -C "${PROGETTO}"
echo "[restore] codice e configurazione ripristinati in ${PROGETTO}"

if [ -n "${DB_CANDIDATE}" ]; then
  # data/ puo non esistere su una macchina nuova: senza questa riga il cp del database fallisce
  mkdir -p "${PROGETTO}/data"
  SAVE="${PROGETTO}/data/kovara.db.pre-${STAMP}"
  [ -f "${PROGETTO}/data/kovara.db" ] && cp "${PROGETTO}/data/kovara.db" "${SAVE}" && echo "[restore] database attuale conservato in ${SAVE}"
  cp "${DB_CANDIDATE}" "${PROGETTO}/data/kovara.db"
  rm -f "${PROGETTO}/data/kovara.db-wal" "${PROGETTO}/data/kovara.db-shm"
  echo "[restore] database ripristinato da ${DB_CANDIDATE}"
else
  echo "[restore] nessuna copia .db trovata per questo stamp: database non toccato"
fi

echo "[restore] verificare con: .venv/bin/python -m pytest"
echo "[restore] NOTA chiavi: data/api_keys.json, data/kovara-session.key, data/jwt.secret e data/tls/ NON sono nell'archivio"
echo "[restore]   (per scelta: i segreti non finiscono nei backup). Dopo un ripristino completo"
echo "[restore]   rigenerare le chiavi: .venv/bin/python scripts/bootstrap.py e poi"
echo "[restore]   .venv/bin/python scripts/pi_session_key.py create"
echo "[restore]   e i materiali di trasporto: .venv/bin/python scripts/make_tls_cert.py"
echo "[restore]   (nuovo certificato: i client vanno rifidati della nuova impronta; il secret JWT viene"
echo "[restore]   ricreato automaticamente al primo avvio del Core, quindi le sessioni esistenti scadono)"
