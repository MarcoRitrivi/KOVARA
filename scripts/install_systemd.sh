#!/usr/bin/env bash
# Installa l'unità systemd del KOVARA Core su questo host.
# Richiede sudo (su questo Raspberry la password è necessaria).
#
#   sudo bash scripts/install_systemd.sh
#
# Effetti: copia l'unit file versionato, daemon-reload, enable + start.
# Rollback: bash scripts/uninstall_systemd.sh
set -euo pipefail

SRC="/home/marco/KOVARA/systemd/kovara-core.service"
DST="/etc/systemd/system/kovara-core.service"
VENV="/home/marco/KOVARA/.venv/bin/uvicorn"

if [ "$(id -u)" != "0" ]; then
  echo "serve root: sudo bash scripts/install_systemd.sh"
  exit 1
fi
[ -f "$SRC" ] || { echo "unit file non trovato: $SRC"; exit 1; }
[ -x "$VENV" ] || { echo "venv mancante: $VENV"; exit 1; }

# Un Core in esecuzione va distinguuto: se il pid appartiene gia' all'unita' systemd non e'
# un avviamento manuale (fermarlo a mano farebbe scattare il Restart). Letto da /proc/<pid>/cgroup.
MANUAL=""; MANAGED=""
for pid in $(pgrep -f "[u]vicorn core.api" 2>/dev/null || true); do
  if grep -q "kovara-core.service" "/proc/${pid}/cgroup" 2>/dev/null; then
    MANAGED="${MANAGED} ${pid}"
  else
    MANUAL="${MANUAL} ${pid}"
  fi
done

if [ -n "$MANUAL" ]; then
  echo "attenzione: un Core avviato a mano è in esecuzione (pid${MANUAL}); fermalo prima:"
  echo "  .venv/bin/python scripts/core_ctl.py stop"
  exit 1
fi
[ -n "$MANAGED" ] && echo "Core già gestito da systemd (pid${MANAGED}): aggiorno l'unità e riavvio"

cp "$SRC" "$DST"
chmod 644 "$DST"
systemctl daemon-reload
if systemctl is-active --quiet kovara-core.service; then
  systemctl enable kovara-core.service
  systemctl restart kovara-core.service
else
  systemctl enable --now kovara-core.service
fi

# uvicorn impiega alcuni secondi a legare la porta: senza attesa il controllo dava un
# falso "non in ascolto" (osservato il 2026-11-25 all'installazione reale)
LISTEN=""
for _ in 1 2 3 4 5 6 7 8 9 10; do
  sleep 3
  LISTEN="$(ss -ltnp | grep ':8082 ' || true)"
  [ -n "$LISTEN" ] && break
done

systemctl status kovara-core.service --no-pager | head -10
echo
if [ -n "$LISTEN" ]; then
  echo "$LISTEN"
else
  echo "8082 non in ascolto entro 30 s: controllare journalctl -u kovara-core"
fi

# Verifica reale del trasporto: il servizio puo' essere in http o https a seconda delle
# Environment dell'unita'. Il certificato autoprodotto va dato in pasto a curl come CA.
CA="/home/marco/KOVARA/data/tls/kovara-lan.crt"
HEALTH=""
if [ -f "$CA" ]; then
  HEALTH="$(curl -s --cacert "$CA" -m 6 https://127.0.0.1:8082/health || true)"
  SCHEMA="https (certificato autoprodotto: $CA)"
fi
if [ -z "$HEALTH" ]; then
  HEALTH="$(curl -s -m 6 http://127.0.0.1:8082/health || true)"
  [ -z "$HEALTH" ] || SCHEMA="http (trasporto in chiaro)"
fi
echo
if [ -n "$HEALTH" ]; then
  echo "health reale su ${SCHEMA}: ${HEALTH}"
else
  echo "health non raggiungibile ne' in https ne' in http: controllare journalctl -u kovara-core"
fi
echo
echo "Servizio attivo su 0.0.0.0:8082 (LAN privata). Trasporto e sessioni letti dall'unita':"
echo "  KOVARA_TLS_ENABLED / KOVARA_JWT_ENABLED -> scripts/core_launcher.py costruisce il comando"
echo "Gestione: systemctl status|restart|stop kovara-core.service"
echo "core_ctl.py riconosce il pid gestito da systemd e si rifiuta di ucciderlo."
echo "Rollback: bash scripts/uninstall_systemd.sh"
