#!/usr/bin/env bash
# Download modelli Vision e OCR sulla Jetson (Fase 3) - SOLO DOPO AUTORIZZAZIONE.
#
#   ssh jetson@192.168.1.24 'bash -s' < scripts/jetson_fetch_models.sh
#
# Regole rispettate (stesse di jetson_prepare_expert.sh):
# - scrittura solo in /home/jetson/ai/models/<famiglia>/
# - nessuna sovrascrittura: se il file esiste gia' si salta
# - download in .part, verifica dimensione + sha256, mv -n atomico
# - nessun servizio toccato: llama-embed.service (8081) e llama-swap/llama-server (8080)
#   non vengono arrestati, riavviati o modificati
# - spazio minimo verificato prima di ogni download
set -euo pipefail

MODEL_DIR_BASE="/home/jetson/ai/models"
MARGIN_KB=200000   # margine di sicurezza su disco

# famiglia | file | url | dimensione_attesa_byte | sha256_atteso
MANIFEST=(
  "minicpm-v-4.7-1b|MiniCPM-V-4_7-1B-Q4_K_M.gguf|https://huggingface.co/openbmb/MiniCPM-V-4.7-1B-gguf/resolve/main/MiniCPM-V-4_7-1B-Q4_K_M.gguf|672003680|f18f594747e5317ab490cff9c06339c9cfb89acbe2f02ebc48a4e167bc23576d"
  "minicpm-v-4.7-1b|mmproj-model-f16-4x.gguf|https://huggingface.co/openbmb/MiniCPM-V-4.7-1B-gguf/resolve/main/mmproj-model-f16-4x.gguf|901033888|1e0ab439877e6896ded59ff24cdd242fdffb236394f6fc4a5b019cbd60bb5f4a"
  "minicpm-ocr-1.0|MiniCPM-OCR-1_0-Q4_K_M.gguf|https://huggingface.co/openbmb/MiniCPM-OCR-1.0-gguf/resolve/main/MiniCPM-OCR-1_0-Q4_K_M.gguf|529106816|c80a703400633f298cc2fddf6d493a541be36918c0801c0b1bf3f14c5703ce49"
  "minicpm-ocr-1.0|mmproj-model-f16-4x.gguf|https://huggingface.co/openbmb/MiniCPM-OCR-1.0-gguf/resolve/main/mmproj-model-f16-4x.gguf|901017536|ceed82261b3b1380c3165f8b37c10117a50093be1362cbfeeb692fa036444682"
)

echo "[fetch] audit preliminare"
free -h | head -2
df -h "${MODEL_DIR_BASE}" | tail -1
[ -d "${MODEL_DIR_BASE}" ] || { echo "[fetch] cartella modelli assente: ${MODEL_DIR_BASE}"; exit 1; }

for entry in "${MANIFEST[@]}"; do
  IFS='|' read -r famiglia file url size sha <<<"${entry}"
  dest="${MODEL_DIR_BASE}/${famiglia}/${file}"
  echo
  echo "[fetch] ${famiglia}/${file} (attesi ${size} byte)"

  if [ -e "${dest}" ]; then
    echo "[fetch] esiste gia': nessuna sovrascrittura. sha256 attuale:"
    sha256sum "${dest}"
    continue
  fi

  need_kb=$(( size / 1024 + MARGIN_KB ))
  avail_kb=$(df --output=avail -k "${MODEL_DIR_BASE}" | tail -1 | tr -d ' ')
  if [ "${avail_kb}" -lt "${need_kb}" ]; then
    echo "[fetch] spazio insufficiente: ${avail_kb} kB disponibili, necessari ${need_kb} kB"
    exit 1
  fi

  mkdir -p "${dest%/*}"
  echo "[fetch] download in ${dest}.part"
  curl -fL --retry 3 --retry-delay 5 --continue-at - -o "${dest}.part" "${url}"

  actual=$(stat -c %s "${dest}.part")
  if [ "${actual}" != "${size}" ]; then
    echo "[fetch] dimensione inattesa: ${actual} byte (attesi ${size}); file conservato come ${dest}.part"
    exit 1
  fi

  echo "[fetch] verifica sha256..."
  actual_sha=$(sha256sum "${dest}.part" | cut -d' ' -f1)
  if [ "${actual_sha}" != "${sha}" ]; then
    echo "[fetch] SHA256 NON CORRISPONDE: atteso ${sha} ottenuto ${actual_sha}"
    mv -n "${dest}.part" "${dest}.bad"
    echo "[fetch] file spostato in ${dest}.bad per ispezione"
    exit 1
  fi

  mv -n "${dest}.part" "${dest}"
  chmod 644 "${dest}"
  echo "[fetch] ok: ${dest} (${actual} byte, sha256 ${actual_sha})"
done

echo
echo "[fetch] stato finale cartelle nuovi esperti:"
ls -lh "${MODEL_DIR_BASE}/minicpm-v-4.7-1b" 2>/dev/null || true
ls -lh "${MODEL_DIR_BASE}/minicpm-ocr-1.0" 2>/dev/null || true
echo
echo "[fetch] spazio residuo:"
df -h "${MODEL_DIR_BASE}" | tail -1
echo "[fetch] nessun servizio arrestato, riavviato o modificato."
echo "[fetch] prossimo passo: aggiungere i profili vision/ocr in config/jetson/swap.yaml"
echo "         (richiede riscrittura del file deployato e reload/riavvio di llama-swap)"
