#!/usr/bin/env bash
# Installa FLUX.2 [klein] 4B (config leggera) sul nodo expert.
# Config scelta per convivere con il modello LLM residente sulla Jetson:
#   denoiser Q4_0 2,46 GB + text encoder Qwen3-4B Q3_K_M 2,08 GB + small decoder 0,11 GB
#   = 4,65 GB di pesi (misurati via API Hugging Face il 2026-11-26)
#
# Esecuzione tipica dal coordinatore:
#   ssh jetson@192.168.1.24 'bash -s' < scripts/jetson_install_flux2_klein.sh
#   ssh jetson@192.168.1.24 'bash -s' --fetch-only < scripts/jetson_install_flux2_klein.sh
#   BASE_DIR=/tmp/prova bash scripts/jetson_install_flux2_klein.sh --fetch-only
#
# Richiede che stable-diffusion.cpp sia gia' buildato (scripts/jetson_install_sd15.sh).
# Regole: scrittura solo sotto BASE_DIR, download in .part con resume, verifica
# dimensione + sha256, mv -n, nessun servizio arrestato o riavviato.
set -euo pipefail

BASE_DIR="${BASE_DIR:-/home/jetson/ai}"
MODEL_ROOT="${MODEL_ROOT:-$BASE_DIR/models}"
SRC_DIR="${SRC_DIR:-$BASE_DIR/stable-diffusion.cpp}"
RAM_MINIMA_MB=5000          # 4,65 GB di pesi + marginali
DISCO_MINIMA_MB=6000        # 4,65 GB + margine

# file | url | dimensione_attesa | sha256_atteso
MANIFEST=(
  "diffusion_models/flux-2-klein-4b-Q4_0.gguf|https://huggingface.co/leejet/FLUX.2-klein-4B-GGUF/resolve/main/flux-2-klein-4b-Q4_0.gguf|2460378560|d1023499ef3f2f82ff7c50e6778495195c1b6cc34835741778868428111f9ff4"
  "text_encoders/Qwen3-4B-Q3_K_M.gguf|https://huggingface.co/unsloth/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q3_K_M.gguf|2075618592|e78ff54a67f3b3f57e637fbf0770d5b73c1e215ea7c0153980f1e8140c2b2486"
  "vae/small_decoder.safetensors|https://huggingface.co/black-forest-labs/FLUX.2-small-decoder/resolve/main/small_decoder.safetensors|111801980|ad783347747561d974f347f1b7377ebca15330621ace6a2e3f8dfaa83f5c211f"
)

FETCH_ONLY=0
[ "${1:-}" = "--fetch-only" ] && FETCH_ONLY=1

mkdir -p "$MODEL_ROOT"

echo "=== audit ==="
echo "host        : $(uname -n) $(uname -m)"
echo "ram libere  : $(free -m | awk '/^Mem:/{print $7}') MB"
echo "disco libero: $(df -m "$MODEL_ROOT" | awk 'NR==2{print $4}') MB in $MODEL_ROOT"
DISCO=$(df -m "$MODEL_ROOT" | awk 'NR==2{print $4}')
RAM_LIBERA=$(free -m | awk '/^Mem:/{print $7}')

if [ "$FETCH_ONLY" != "1" ]; then
  [ -x "$SRC_DIR/build/bin/sd-cli" ] || { echo "ERRORE: sd-cli non buildato. Esegui prima jetson_install_sd15.sh"; exit 1; }
  echo "sd-cli      : $SRC_DIR/build/bin/sd-cli"
fi

TOTALE=0
for entry in "${MANIFEST[@]}"; do
  IFS='|' read -r path url size sha <<< "$entry"
  DEST="$MODEL_ROOT/$path"
  TOTALE=$((TOTALE + size))
  mkdir -p "$(dirname "$DEST")"
  echo
  echo "=== $path (attesi $size byte) ==="
  if [ -f "$DEST" ] && [ "$(stat -c %s "$DEST")" -eq "$size" ]; then
    echo "gia' presente e della dimensione giusta: $DEST"
    continue
  fi
  if [ "$DISCO" -lt "$DISCO_MINIMA_MB" ]; then
    echo "ERRORE: disco insufficiente (${DISCO} MB < ${DISCO_MINIMA_MB} MB)"; exit 1
  fi
  PART="$DEST.part"
  curl -L -C - --retry 3 --retry-delay 5 -o "$PART" "$url"
  got=$(stat -c %s "$PART")
  [ "$got" -eq "$size" ] || { echo "ERRORE: dimensione $got != attesa $size"; exit 1; }
  got_sha=$(sha256sum "$PART" | awk '{print $1}')
  [ "$got_sha" = "$sha" ] || { echo "ERRORE: sha256 $got_sha != atteso $sha"; exit 1; }
  echo "verificato: $got byte sha256 $got_sha"
  mv -n "$PART" "$DEST"
done

echo
echo "pesi totale FLUX.2 klein 4B (leggero): $TOTALE byte"

if [ "$FETCH_ONLY" = "1" ]; then
  echo "--fetch-only: fermato qui"; exit 0
fi

[ "$RAM_LIBERA" -ge "$RAM_MINIMA_MB" ] || echo "NOTA: RAM libere ${RAM_LIBERA} MB sotto la soglia consigliata ${RAM_MINIMA_MB} MB"

echo
echo "=== prova reale (1024x1024, 4 passi, cfg 1.0 come da guida) ==="
OUT="$MODEL_ROOT/out/flux2_klein_prova.png"
mkdir -p "$MODEL_ROOT/out"
if [ -e "$OUT" ]; then echo "output prova gia' presente (non sovrascritto): $OUT"; else
  /usr/bin/time -v "$SRC_DIR/build/bin/sd-cli" \
    --diffusion-model "$MODEL_ROOT/diffusion_models/flux-2-klein-4b-Q4_0.gguf" \
    --vae "$MODEL_ROOT/vae/small_decoder.safetensors" \
    --llm "$MODEL_ROOT/text_encoders/Qwen3-4B-Q3_K_M.gguf" \
    -p "logo minimalista per uno studio dentistico, segno grafico pulito, azzurro e bianco, sfondo uniforme" \
    --cfg-scale 1.0 --steps 4 -H 1024 -W 1024 --seed 42 -o "$OUT" 2>&1 \
    | egrep -i "Maximum resident|Elapsed \(wall|Generation duration" || true
fi
[ -f "$OUT" ] && echo "immagine generata: $OUT ($(stat -c %s "$OUT") byte)" || echo "NESSUNA IMMAGINE: generazione fallita"

echo
echo "ram libere ora: $(free -m | awk '/^Mem:/{print $7}') MB"
echo "llama-swap  : $(systemctl is-active llama-swap.service 2>/dev/null || echo non gestito)"
echo "llama-embed : $(systemctl is-active llama-embed.service 2>/dev/null || echo non gestito)"
