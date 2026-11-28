#!/usr/bin/env bash
# Genera un'immagine sul nodo expert (SD1.5 o FLUX.2 klein 4B) e la riporta nel Core.
#
#   scripts/image_generate.sh "logo minimale azzurro per studio dentistico"
#   scripts/image_generate.sh "ritratto professionale, luce soft" --model flux2 --size 1024x1024
#   scripts/image_generate.sh "una sala d'attesa moderna" --model sd15 --steps 25 --cfg 7.0 --seed 7
#
# Nessuna dipendenza nuova sul Core: ssh + scp + verifica locale del PNG.
set -euo pipefail

HOST="${KOVARA_EXPERT_SSH:-jetson@192.168.1.24}"
SD_HOME="${SD_HOME:-/home/jetson/ai}"
SD_BIN="$SD_HOME/stable-diffusion.cpp/build/bin/sd-cli"
MODELS="$SD_HOME/models"
OUT_DIR="${OUT_DIR:-/home/marco/KOVARA/data/testimg/generated}"

PROMPT="${1:-}"
[ -n "$PROMPT" ] || { echo 'uso: image_generate.sh "prompt" [--model sd15|flux2] [--steps N] [--cfg X] [--seed S] [--size WxH]'; exit 2; }
shift

MODEL="sd15"; STEPS=""; CFG=""; SEED=42; W=512; H=512
while [ $# -gt 0 ]; do
  case "$1" in
    --model) MODEL="$2"; shift 2 ;;
    --steps) STEPS="$2"; shift 2 ;;
    --cfg)   CFG="$2";   shift 2 ;;
    --seed)  SEED="$2";  shift 2 ;;
    --size)  W="${2%%x*}"; H="${2##*x}"; shift 2 ;;
    *) echo "opzione sconosciuta: $1"; exit 2 ;;
  esac
done

case "$MODEL" in
  sd15)
    [ -n "$STEPS" ] || STEPS=20
    [ -n "$CFG" ]   || CFG=6.0
    SD_ARGS="-m '$MODELS/sd1.5/stable-diffusion-v1-5-pruned-emaonly-Q4_0.gguf' -n 'low quality, blurry, watermark, text' --cfg-scale $CFG"
    ;;
  flux2)
    [ -n "$STEPS" ] || STEPS=4
    [ -n "$CFG" ]   || CFG=1.0
    W=1024; H=1024   # FLUX.2 klein lavora a 1024; la risoluzione resta quella nativa
    SD_ARGS="--diffusion-model '$MODELS/diffusion_models/flux-2-klein-4b-Q4_0.gguf' --vae '$MODELS/vae/small_decoder.safetensors' --llm '$MODELS/text_encoders/Qwen3-4B-Q3_K_M.gguf' --cfg-scale $CFG"
    ;;
  *) echo "model sconosciuto: $MODEL (sd15 | flux2)"; exit 2 ;;
esac

NAME="${MODEL}_$(date +%Y%m%d-%H%M%S).png"
REMOTE_OUT="$MODELS/out"
LOCAL="$OUT_DIR/$NAME"
mkdir -p "$OUT_DIR"

echo "=== generazione su $HOST (model=$MODEL steps=$STEPS cfg=$CFG seed=$SEED ${W}x${H}) ==="
T0=$(date +%s)
ssh -o BatchMode=yes -o ConnectTimeout=8 "$HOST" "
  set -e
  [ -x '$SD_BIN' ] || { echo 'ERRORE: sd-cli non presente: $SD_BIN'; exit 1; }
  mkdir -p '$REMOTE_OUT'
  '$SD_BIN' $SD_ARGS \
    -p '$PROMPT' --steps $STEPS -H $H -W $W --seed $SEED \
    -o '$REMOTE_OUT/$NAME' 2>&1 | egrep -i 'model family|Diffusion model weights|Conditioner model weights|VAE weights|sampling started|error|failed' || true
  stat -c '%n %s byte' '$REMOTE_OUT/$NAME'
"
echo "tempo totale (ssh+generazione+overhead): $(( $(date +%s) - T0 )) s"

echo
echo "=== trasferimento sul Core ==="
scp -q "$HOST:$REMOTE_OUT/$NAME" "$LOCAL"

echo "=== verifica locale reale ==="
[ -f "$LOCAL" ] || { echo "ERRORE: file locale assente"; exit 1; }
head -c 8 "$LOCAL" | od -An -tx1 | tr -d ' \n' | grep -q '89504e470d0a1a0a' \
  && echo "magic PNG: corretto" || { echo "ERRORE: magic non PNG"; exit 1; }
echo "file   : $LOCAL ($(stat -c %s "$LOCAL") byte)"
command -v file >/dev/null && file "$LOCAL" || true
echo "sha256 : $(sha256sum "$LOCAL" | awk '{print $1}')"
