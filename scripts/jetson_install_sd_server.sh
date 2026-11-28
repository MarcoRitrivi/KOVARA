#!/usr/bin/env bash
# Installa e verifica il servizio sd-server (esperto immagine KOVARA) sulla Jetson.
#
# Due passi separati, perche' il deploy di una unita' systemd richiede root e la
# password sudo non deve comparire in nessun comando:
#
#   1) copia dell'unita' (senza root)
#      scp systemd/jetson-sd-server.service jetson@192.168.1.24:/tmp/
#   2) installazione (sudo chiede il password a te, interattivamente)
#      ssh -t jetson@192.168.1.24 'sudo bash -s' < scripts/jetson_install_sd_server.sh
#
# Verifiche senza root (si possono ripetere quante volte si vuole):
#   ssh jetson@192.168.1.24 'bash -s' -- --verify-only < scripts/jetson_install_sd_server.sh
#
# Cosa NON fa: non tocca llama-swap.service (8080), non tocca llama-embed.service
# (8081, servizio PROTETTO), non modifica swap.yaml.
set -euo pipefail

UNIT_NAME="jetson-sd-server.service"
UNIT_SRC="/tmp/${UNIT_NAME}"
UNIT_DST="/etc/systemd/system/${UNIT_NAME}"
PORT="${PORT:-8083}"
MODE="${1:-install}"

serve_attivo() {
  systemctl is-active "$UNIT_NAME" 2>/dev/null || echo "non attivo"
}

verifica() {
  echo
  echo "=== verifiche reali sul servizio ($PORT) ==="
  echo "unita' installata : $([ -f "$UNIT_DST" ] && echo si || echo NO)"
  echo "attivo            : $(serve_attivo)"
  echo "ascolto           : $(ss -ltnp 2>/dev/null | grep -w "$PORT" | head -1 || echo 'nessun ascolto sulla porta')"
  echo
  echo "--- GET /sdcpp/v1/models/status (sondaggio di salute usato dal Core) ---"
  curl -s -m 20 "http://127.0.0.1:$PORT/sdcpp/v1/models/status" | head -c 600; echo
  echo "--- GET /health (sd-server non lo espone: deve rispondere 404) ---"
  curl -s -o /dev/null -w "HTTP %{http_code}\n" -m 20 "http://127.0.0.1:$PORT/health"
  echo "--- GET /v1/models (da questo output va preso model_id in config/experts.json) ---"
  curl -s -m 20 "http://127.0.0.1:$PORT/v1/models" | head -c 400; echo
  echo "--- memoria del servizio ---"
  systemctl show "$UNIT_NAME" -p MemoryCurrent -p MemoryMax -p MemoryHigh 2>/dev/null || true
  echo "--- llama-swap e llama-embed (non devono essere cambiati) ---"
  echo "llama-swap  : $(systemctl is-active llama-swap.service 2>/dev/null || echo non gestito)"
  echo "llama-embed : $(systemctl is-active llama-embed.service 2>/dev/null || echo non gestito)"
  echo "ram libere  : $(free -m | awk '/^Mem:/{print $7}') MB"
}

if [ "$MODE" = "--verify-only" ]; then
  verifica
  exit 0
fi

[ "$(id -u)" = "0" ] || { echo "ERRORE: install richiede root (ssh -t jetson@… 'sudo bash -s')"; exit 1; }
[ -f "$UNIT_SRC" ] || { echo "ERRORE: unita' non trovata in $UNIT_SRC (fare prima lo scp)"; exit 1; }

BIN="${BIN:-/home/jetson/ai/stable-diffusion.cpp/build-cuda-min/bin/sd-server}"
MODEL="${MODEL:-/home/jetson/ai/models/sd1.5/stable-diffusion-v1-5-pruned-emaonly-Q4_0.gguf}"

echo "=== precondizioni ==="
echo "binario   : $BIN"
[ -x "$BIN" ] || { echo "ERRORE: sd-server non buildato in $BIN (vedi scripts/jetson_build_sd_cuda.sh --no-cutlass)"; exit 1; }
echo "help reale del binario (i flag di ExecStart vanno confrontati con questo):"
"$BIN" --help 2>&1 | head -25 || true
echo "modello   : $MODEL ($(stat -c %s "$MODEL" 2>/dev/null || echo ASSENTE) byte)"
[ -f "$MODEL" ] || { echo "ERRORE: modello assente"; exit 1; }
echo "porta $PORT libera: $(ss -ltn 2>/dev/null | grep -qw "$PORT" && echo 'NO, gia in uso' || echo 'si')"
echo "ram libere: $(free -m | awk '/^Mem:/{print $7}') MB (sd-server ha MemoryMax=5200M nell'unita')"

echo
echo "=== installazione unita' ==="
install -m 644 "$UNIT_SRC" "$UNIT_DST"
systemctl daemon-reload
if systemctl is-active --quiet "$UNIT_NAME"; then
  # Unita' gia' in esecuzione: senza restart la nuova ExecStart non verrebbe applicata
  # (misurato il 2026-11-26: `enable --now` su un servizio attivo non lo riavvia).
  echo "servizio gia' attivo: lo riavvio per applicare la nuova ExecStart"
  systemctl restart "$UNIT_NAME"
else
  systemctl enable --now "$UNIT_NAME"
fi
sleep 8
verifica
