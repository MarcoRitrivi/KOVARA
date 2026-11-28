#!/usr/bin/env bash
# Rimuove kovara-extension dalle estensioni Pi Agent (solo la copia installata
# da scripts/install_extension.sh). Non tocca altre estensioni.
set -euo pipefail

DEST="${HOME}/.pi/agent/extensions/kovara-extension"
if [ -d "${DEST}" ]; then
  rm -r "${DEST}"
  echo "kovara-extension rimossa da ${DEST}"
else
  echo "kovara-extension non presente in ${DEST}"
fi
