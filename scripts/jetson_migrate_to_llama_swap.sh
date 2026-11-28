#!/usr/bin/env bash
# Migrazione della Jetson a llama-swap (richiede root sulla Jetson).
#
# Cosa fa, in ordine, senza toccare llama-embed.service (Nomic, 8081):
#   1. verifica binario e configurazione
#   2. ferma eventuali llama-swap avviati a mano
#   3. ferma lfm25.service (NON lo rimuove e NON modifica il suo unit file)
#   4. installa /etc/systemd/system/llama-swap.service dal file versionato in KOVARA
#   5. abilita e avvia llama-swap in ascolto su 0.0.0.0:8080
#
# Rollback: scripts/jetson_rollback_llama_swap.sh
set -euo pipefail

BASE="/home/jetson/ai/llama-swap"
UNIT_SRC="${BASE}/llama-swap.service"
UNIT_DST="/etc/systemd/system/llama-swap.service"

if [ "$(id -u)" != "0" ]; then
  echo "[migrazione] deve girare come root sulla Jetson"
  exit 1
fi

echo "[migrazione] prerequisiti"
[ -x "${BASE}/llama-swap" ] || { echo "llama-swap non installato"; exit 1; }
[ -f "${BASE}/swap.yaml" ] || { echo "swap.yaml non presente"; exit 1; }
[ -f "${UNIT_SRC}" ] || { echo "unit file non copiato (${UNIT_SRC})"; exit 1; }
systemctl is-active --quiet llama-embed.service && echo "[migrazione] llama-embed.service attivo: verra' lasciato intatto"

echo "[migrazione] fermo llama-swap avviati a mano"
pkill -f "[l]lama-swap -config" 2>/dev/null || true
sleep 2

echo "[migrazione] fermo lfm25.service (unit file conservato, servizio gia' disabled)"
systemctl stop lfm25.service
sleep 3
ss -ltnp | grep ':8080 ' || echo "[migrazione] porta 8080 ora libera"

echo "[migrazione] installo unit file"
cp "${UNIT_SRC}" "${UNIT_DST}"
chmod 644 "${UNIT_DST}"
systemctl daemon-reload

echo "[migrazione] abilito e avvio llama-swap"
systemctl enable --now llama-swap.service
sleep 5
systemctl status llama-swap.service --no-pager | head -8

echo "[migrazione] llama-embed.service dopo la migrazione:"
systemctl is-active llama-embed.service
systemctl is-enabled llama-embed.service

echo "[migrazione] RAM dopo il preload di General:"
free -h | head -2
echo "[migrazione] completata. Verifica attesa: curl http://127.0.0.1:8080/v1/models"
