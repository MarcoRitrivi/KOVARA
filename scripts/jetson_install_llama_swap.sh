#!/usr/bin/env bash
# Installazione llama-swap sulla Jetson (read-only verso i servizi esistenti).
# Eseguito sulla Jetson: ssh jetson@192.168.1.24 'bash -s' < scripts/jetson_install_llama_swap.sh
set -euo pipefail

VERSIONE="v275"
ASSET="llama-swap_275_linux_arm64.tar.gz"
URL="https://github.com/mostlygeek/llama-swap/releases/download/${VERSIONE}/${ASSET}"
BASE="/home/jetson/ai/llama-swap"
LLAMA="/home/jetson/ai/llama.cpp/build/bin/llama-server"

echo "[install] llama-server presente: $([ -x "$LLAMA" ] && echo si || echo NO)"
mkdir -p "${BASE}"

if [ -x "${BASE}/llama-swap" ]; then
  echo "[install] llama-swap già installato:"
  "${BASE}/llama-swap" --version 2>&1 | head -3
  exit 0
fi

echo "[install] download ${ASSET}"
curl -fL --retry 3 --continue-at - -o "${BASE}/${ASSET}" "${URL}"
tar xzf "${BASE}/${ASSET}" -C "${BASE}"
chmod +x "${BASE}/llama-swap"
rm -f "${BASE}/${ASSET}"
echo "[install] versione installata:"
"${BASE}/llama-swap" --version 2>&1 | head -3
echo "[install] nessun servizio fermato o modificato"
