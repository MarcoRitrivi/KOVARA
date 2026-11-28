#!/usr/bin/env bash
# Rimuove l'unita systemd del KOVARA Core da questo host.
#   sudo bash scripts/uninstall_systemd.sh
# Il servizio viene fermato e disabilitato; i dati (data/) e il codice restano.
set -euo pipefail

DST="/etc/systemd/system/kovara-core.service"

if [ "$(id -u)" != "0" ]; then
  echo "serve root: sudo bash scripts/uninstall_systemd.sh"
  exit 1
fi

if [ ! -f "$DST" ]; then
  echo "unita non installata: $DST"
  exit 0
fi

systemctl disable --now kovara-core.service 2>/dev/null || true
rm -f "$DST"
systemctl daemon-reload
echo "kovara-core.service rimossa."
echo "Per riavviare a mano: scripts/run_core.sh"
