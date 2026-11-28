#!/usr/bin/env bash
# Preparazione dell'esperto Coder sulla Jetson (Fase 3) — DA ESEGUIRE SOLO
# DOPO CHE L'ACCESSO SSH SARÀ AUTORIZZATO.
#
# Esempio d'uso (non ancora eseguibile: ssh jetson@192.168.1.24 oggi dà
# Permission denied):
#   ssh jetson@192.168.1.24 'bash -s' < scripts/jetson_prepare_expert.sh
#
# Regole rispettate:
# - nessuna scrittura fuori da /home/jetson/ai/models/<famiglia>/
# - stessa struttura delle cartelle esistenti (lfm2.5-8b-a1b/, embeddings/)
# - nessun sovrascrivere: se il file esiste già si ferma
# - nessun contatto con i servizi: llama-server 8080 e Nomic 8081 non vengono
#   toccati, arrestati o riavviati
# - download in .part + verifica dimensione + mv atomico
set -euo pipefail

MODEL_DIR_BASE="/home/jetson/ai/models"
FAMIGLIA="minicpm5-2b"
FILE="MiniCPM5-2B-Q4_K_M.gguf"
URL="https://huggingface.co/openbmb/MiniCPM5-2B-GGUF/resolve/main/MiniCPM5-2B-Q4_K_M.gguf"
DIMENSIONE_ATTESA=1561318368          # byte, verificata via API Hugging Face
DEST="${MODEL_DIR_BASE}/${FAMIGLIA}/${FILE}"

echo "[jetson] audit rapido prima del download"
free -h | head -2
df -h "${MODEL_DIR_BASE}" | tail -1
ls -1 "${MODEL_DIR_BASE}" || { echo "[jetson] cartella modelli non trovata: ${MODEL_DIR_BASE}"; exit 1; }

if [ -e "${DEST}" ]; then
  echo "[jetson] ${DEST} esiste già: nessuna sovrascrittura,operazione interrotta"
  exit 0
fi

SPAZIO=$(df --output=avail -k "${MODEL_DIR_BASE}" | tail -1)
if [ "${SPAZIO}" -lt $(( DIMENSIONE_ATTESA / 1024 + 300000 )) ]; then
  echo "[jetson] spazio insufficiente: ${SPAZIO} kB disponibili per ${FILE}"
  exit 1
fi

mkdir -p "${DEST%/*}"
echo "[jetson] download in ${DEST}.part"
curl -fL --retry 3 --continue-at - -o "${DEST}.part" "${URL}"

ACTUAL=$(stat -c %s "${DEST}.part")
if [ "${ACTUAL}" != "${DIMENSIONE_ATTESA}" ]; then
  echo "[jetson] dimensione inattesa: ${ACTUAL} byte (attesi ${DIMENSIONE_ATTESA}); file lasciato come ${DEST}.part per controllo"
  exit 1
fi

mv -n "${DEST}.part" "${DEST}"
chmod 644 "${DEST}"
echo "[jetson] modello pronto: ${DEST}"
echo "[jetson] sha256 (da registrare in docs/MODELS.md):"
sha256sum "${DEST}"
echo "[jetson] NON è stato avviato, fermato o modificato nessun servizio."
echo "[jetson] passo successivo (richiede autorizzazione): decidere come servire il modello"
echo "         (llama-server su porta dedicata o llama-swap), verificando RAM libera."
