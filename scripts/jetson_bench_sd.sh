#!/usr/bin/env bash
# Benchmark SD1.5 sulla Jetson: confronto backend CPU vs CUDA (Orin sm_87).
#
#   ssh jetson@192.168.1.24 'bash -s' < scripts/jetson_bench_sd.sh --cuda
#   ssh jetson@192.168.1.24 'bash -s' < scripts/jetson_bench_sd.sh --cpu
#   ssh jetson@192.168.1.24 'bash -s' < scripts/jetson_bench_sd.sh --both
#
# Confronto onesto: STESSO modello, stesso prompt, stessa risoluzione, stessi
# passi, stessa cfg, stesso seed. Cambia solo l'eseguibile (build CPU o
# build-cuda). I numeri si scrivono in $RESULT_FILE cosi' resta traccia anche
# se la sessione ssh cade.
#
# Baseline gia' misurata (CPU, 2026-11-26 16:57, log /home/jetson/ai/sd_run.log):
#   512x512, 20 passi, cfg 6.0, seed 42 -> 45,5 s/passo, sampling 910,18 s,
#   totale 1010 s, VAE decode 98,57 s
set -euo pipefail

BASE_DIR="${BASE_DIR:-/home/jetson/ai}"
MODEL="$BASE_DIR/models/sd1.5/stable-diffusion-v1-5-pruned-emaonly-Q4_0.gguf"
OUT_DIR="$BASE_DIR/models/bench"
RESULT_FILE="${RESULT_FILE:-$BASE_DIR/sd_bench.txt}"
PROMPT="${PROMPT:-a professional product photograph of a dental mirror on a clean clinical table, soft studio light}"
NEG="${NEG:-low quality, blurry, watermark, text}"
H="${H:-512}"; W="${W:-512}"; STEPS="${STEPS:-20}"; CFG="${CFG:-6.0}"; SEED="${SEED:-42}"
RAM_MINIMA_MB="${RAM_MINIMA_MB:-2500}"

MODE="${1:---cuda}"
case "$MODE" in
  --cuda) RUN_CUDA=1; RUN_CPU=0 ;;
  --cpu)  RUN_CUDA=0; RUN_CPU=1 ;;
  --both) RUN_CUDA=1; RUN_CPU=1 ;;
  *) echo "modalita' sconosciuta: $MODE (--cuda|--cpu|--both)"; exit 2 ;;
esac

[ -f "$MODEL" ] || { echo "ERRORE: modello assente: $MODEL"; exit 1; }
mkdir -p "$OUT_DIR"

run_one() {
  local tag="$1"
  local bin="$2"
  local out="$OUT_DIR/prova_sd15_${tag}.png"
  echo
  echo "=== run $tag ($bin) ==="
  if [ ! -x "$bin" ]; then echo "SALTO: eseguibile assente o non eseguibile: $bin"; return 1; fi
  local ram; ram=$(free -m | awk '/^Mem:/{print $7}')
  if [ "$ram" -lt "$RAM_MINIMA_MB" ]; then
    echo "SALTO: RAM libere ${ram} MB < ${RAM_MINIMA_MB} MB (guardia dichiarata, non provo)"
    return 1
  fi
  if [ -e "$out" ]; then echo "output gia' presente, non sovrascrivo: $out"; return 0; fi
  local log="$OUT_DIR/run_${tag}.log"
  local t0 t1
  t0=$(date +%s)
  /usr/bin/time -v "$bin" \
    -m "$MODEL" \
    -p "$PROMPT" -n "$NEG" \
    --steps "$STEPS" --cfg-scale "$CFG" -H "$H" -W "$W" --seed "$SEED" \
    -o "$out" > "$log" 2>&1 || echo "ERRORE: run $tag fallita (vedi $log)"
  t1=$(date +%s)
  echo "--- misure $tag ---"
  echo "tempo totale   : $((t1 - t0)) s"
  grep -oE "sampling started: method=[a-z_]+, steps=[0-9]+" "$log" | tail -1 || true
  grep -oE "sampling completed, taking [0-9.]+s" "$log" | tail -1 || true
  grep -oE "computing vae decode graph completed, taking [0-9.]+s" "$log" | tail -1 || true
  grep -oE "[0-9.]+s/it" "$log" | tail -1 || true
  grep -E "Maximum resident set size|Elapsed \(wall clock\)" "$log" || true
  grep -iE "backend|cuda" "$log" | grep -vE "Building|nvcc" | head -4 || true
  if [ -f "$out" ]; then
    echo "immagine       : $out ($(stat -c %s "$out") byte)"
    echo "sha256         : $(sha256sum "$out" | awk '{print $1}')"
  else
    echo "immagine       : NESSUNA (generazione fallita)"
  fi
  echo "ram libere dopo: $(free -m | awk '/^Mem:/{print $7}') MB"
  {
    echo "$(date -u +%FT%TZ) tag=$tag totale=$((t1 - t0))s $(grep -oE 'sampling completed, taking [0-9.]+s' "$log" | tail -1) $(grep -oE '[0-9.]+s/it' "$log" | tail -1)"
  } >> "$RESULT_FILE"
}

echo "=== condizioni comuni ==="
echo "modello : $MODEL"
echo "risolta : ${W}x${H}  steps=$STEPS cfg=$CFG seed=$SEED"
echo "ram     : $(free -m | awk '/^Mem:/{print $7}') MB libere / $(free -m | awk '/^Mem:/{print $2}') MB totali"
echo "swap    : $(free -m | awk '/^Swap:/{print $3}') MB usati su $(free -m | awk '/^Swap:/{print $2}')"
echo "llama-swap  : $(systemctl is-active llama-swap.service 2>/dev/null || echo non gestito) (non lo tocco)"
echo "llama-embed : $(systemctl is-active llama-embed.service 2>/dev/null || echo non gestito) (non lo tocco)"

[ "$RUN_CPU" = "1" ] && run_one cpu "$BASE_DIR/stable-diffusion.cpp/build/bin/sd-cli" || true
[ "$RUN_CUDA" = "1" ] && run_one cuda "$BASE_DIR/stable-diffusion.cpp/build-cuda/bin/sd-cli" || true

echo
echo "=== risultati accumulati in $RESULT_FILE ==="
tail -10 "$RESULT_FILE" 2>/dev/null || echo "(nessun risultato scritto)"
echo "servizi dopo il run: llama-swap=$(systemctl is-active llama-swap.service 2>/dev/null) llama-embed=$(systemctl is-active llama-embed.service 2>/dev/null)"
