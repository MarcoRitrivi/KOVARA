#!/usr/bin/env bash
# Installa SD1.5 + stable-diffusion.cpp sul nodo expert (Jetson).
#
# Esecuzione tipica dal coordinatore:
#   ssh jetson@192.168.1.24 'bash -s' < scripts/jetson_install_sd15.sh
#   ssh jetson@192.168.1.24 'bash -s' --fetch-only < scripts/jetson_install_sd15.sh
#   BASE_DIR=/tmp/prova bash scripts/jetson_install_sd15.sh --fetch-only   # prova locale
#
# Regole rispettate (stesse di jetson_prepare_expert.sh):
# - scrittura SOLO sotto BASE_DIR (default /home/jetson/ai) e MODEL_DIR
# - nessuna sovrascrittura: download in .part, verifica dimensione + sha256, mv -n
# - nessun servizio toccato: llama-swap.service (8080) e llama-embed.service (8081)
#   non vengono arrestati, riavviati o modificati
# - RAM e spazio verificati prima del download e prima della compilazione
set -euo pipefail

BASE_DIR="${BASE_DIR:-/home/jetson/ai}"
MODEL_DIR="${MODEL_DIR:-$BASE_DIR/models/sd1.5}"
SRC_DIR="${SRC_DIR:-$BASE_DIR/stable-diffusion.cpp}"
BUILD_JOBS="${BUILD_JOBS:-2}"

FILE="stable-diffusion-v1-5-pruned-emaonly-Q4_0.gguf"
URL="https://huggingface.co/second-state/stable-diffusion-v1-5-GGUF/resolve/main/$FILE"
DIMENSIONE_ATTESA=1566768416
SHA256_ATTESO="b8944e9fe0b69b36ae1b5bb0185b3a7b8ef14347fe0fa9af6c64c4829022261f"
DISCO_MINIMA_MB=3000        # pesi + build
RAM_MINIMA_MB=3500          # weights 1,57 GB + latenti + buffer

FETCH_ONLY=0
[ "${1:-}" = "--fetch-only" ] && FETCH_ONLY=1

mkdir -p "$BASE_DIR" "$MODEL_DIR"

echo "=== audit nodo ==="
echo "host        : $(uname -n) $(uname -m)"
RAM_LIBERA=$(free -m | awk '/^Mem:/{print $7}')
DISCO=$(df -m "$BASE_DIR" | awk 'NR==2{print $4}')
echo "ram libere  : ${RAM_LIBERA} MB"
echo "disco libero: ${DISCO} MB in $BASE_DIR"
for c in curl git cmake g++ make sha256sum; do
  printf "%-10s: %s\n" "$c" "$(command -v "$c" || echo ASSENTE)"
done
echo "llama-swap  : $(systemctl is-active llama-swap.service 2>/dev/null || echo non gestito)"
echo "llama-embed : $(systemctl is-active llama-embed.service 2>/dev/null || echo non gestito)"

mkdir -p "$MODEL_DIR"

echo
echo "=== peso modello: $FILE ==="
DEST="$MODEL_DIR/$FILE"
if [ -f "$DEST" ]; then
  echo "gia' presente: $DEST ($(stat -c %s "$DEST") byte) — nessun download"
else
  if [ "$DISCO" -lt "$DISCO_MINIMA_MB" ]; then
    echo "ERRORE: disco insufficiente (${DISCO} MB < ${DISCO_MINIMA_MB} MB)"; exit 1
  fi
  PART="$DEST.part"
  echo "download in corso (resume attivo) -> $PART"
  curl -L -C - --retry 3 --retry-delay 5 -o "$PART" "$URL"
  got=$(stat -c %s "$PART")
  [ "$got" -eq "$DIMENSIONE_ATTESA" ] || { echo "ERRORE: dimensione $got != attesa $DIMENSIONE_ATTESA"; exit 1; }
  echo "dimensione verificata: $got byte"
  echo "sha256 in calcolo..."
  got_sha=$(sha256sum "$PART" | awk '{print $1}')
  [ "$got_sha" = "$SHA256_ATTESO" ] || { echo "ERRORE: sha256 $got_sha != atteso $SHA256_ATTESO"; exit 1; }
  echo "sha256 verificato: $got_sha"
  mv -n "$PART" "$DEST"
  echo "installato: $DEST"
fi

if [ "$FETCH_ONLY" = "1" ]; then
  echo "--fetch-only: fermato qui (nessuna compilazione)"; exit 0
fi

echo
echo "=== stable-diffusion.cpp: sorgente ==="
if [ -d "$SRC_DIR/.git" ]; then
  echo "checkout esistente in $SRC_DIR"
else
  if [ -e "$SRC_DIR" ]; then echo "ERRORE: $SRC_DIR esiste e non e' un checkout git"; exit 1; fi
  git clone --recursive https://github.com/leejet/stable-diffusion.cpp "$SRC_DIR"
fi
( cd "$SRC_DIR" && git submodule update --init --recursive )

echo
echo "=== verifica risorse pre-build ==="
RAM_LIBERA=$(free -m | awk '/^Mem:/{print $7}')
[ "$RAM_LIBERA" -ge "$RAM_MINIMA_MB" ] || { echo "ERRORE: RAM libere ${RAM_LIBERA} MB < ${RAM_MINIMA_MB} MB"; exit 1; }

echo
echo "=== build (CPU, senza WebP/WebM, -j$BUILD_JOBS per non saturare la RAM) ==="
cmake -S "$SRC_DIR" -B "$SRC_DIR/build" \
  -DCMAKE_BUILD_TYPE=Release \
  -DGGML_NATIVE=ON \
  -DSD_WEBP=OFF -DSD_WEBM=OFF
cmake --build "$SRC_DIR/build" --config Release -j "$BUILD_JOBS"

echo
echo "=== executables ==="
ls -l "$SRC_DIR/build/bin/sd-cli" "$SRC_DIR/build/bin/sd-server" 2>/dev/null || ls -l "$SRC_DIR/build" | head -20

echo
echo "=== prova reale di generazione (512x512, 20 passi, seed fisso) ==="
OUT="$MODEL_DIR/prova_sd15.png"
if [ -e "$OUT" ]; then echo "output prova gia' presente: $OUT (non sovrascritto)"; else
  /usr/bin/time -v "$SRC_DIR/build/bin/sd-cli" \
    -m "$DEST" \
    -p "a professional product photograph of a dental mirror on a clean clinical table, soft studio light" \
    -n "low quality, blurry, watermark, text" \
    --steps 20 --cfg-scale 6.0 -H 512 -W 512 --seed 42 \
    -o "$OUT" 2>&1 | egrep -i "Maximum resident|Elapsed|Generation duration|time" || true
fi
[ -f "$OUT" ] && echo "immagine generata: $OUT ($(stat -c %s "$OUT") byte)" || echo "NESSUNA IMMAGINE: generazione fallita"

echo
echo "=== post-verifica ==="
command -v file >/dev/null && file "$OUT" 2>/dev/null || true
echo "ram libere ora: $(free -m | awk '/^Mem:/{print $7}') MB"
echo "llama-swap  : $(systemctl is-active llama-swap.service 2>/dev/null || echo non gestito)"
echo "llama-embed : $(systemctl is-active llama-embed.service 2>/dev/null || echo non gestito)"
