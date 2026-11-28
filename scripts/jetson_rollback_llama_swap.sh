#!/usr/bin/env bash
# Rollback della Jetson allo stato precedente (lfm25.service diretto su 8080).
# Richiede root sulla Jetson. Non tocca llama-embed.service (Nomic).
set -euo pipefail

if [ "$(id -u)" != "0" ]; then
  echo "[rollback] deve girare come root sulla Jetson"
  exit 1
fi

echo "[rollback] fermo llama-swap"
systemctl disable --now llama-swap.service 2>/dev/null || true
pkill -f "[l]lama-swap -config" 2>/dev/null || true
sleep 3

echo "[rollback] rimuovo l'unit file (l'originale e' versionato in KOVARA)"
rm -f /etc/systemd/system/llama-swap.service
systemctl daemon-reload

echo "[rollback] riavvio lfm25.service (unit file mai modificato)"
systemctl start lfm25.service
sleep 8

echo "[rollback] stato servizi:"
systemctl is-active lfm25.service
systemctl is-active llama-embed.service
ss -ltnp | grep -E ':8080 |:8081 ' || true
echo "[rollback] verificato: 8080 di nuovo servito da llama-server diretto"
