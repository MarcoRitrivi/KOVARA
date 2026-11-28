#!/usr/bin/env bash
# Installa la chiave pubblica KOVARA sulla Jetson: dopo, ogni operazione SSH
# avviene senza password e senza che la password compaia in un comando.
#
# ESEGUIRE QUESTO SCRIPT TUO, in un terminale interattivo:
#   bash scripts/jetson_setup_key.sh
#
# La password viene letta con `read -rs` (non finisce in history, non viene
# scritta su disco, non passa per la riga di comando) e vive solo nell'ambiente
# di questo processo fino al completamento.
#
# OpenSSH >= 8.4 serve per SSH_ASKPASS_REQUIRE=force (qui 8.9p1, verificato).
set -euo pipefail

HOST="${1:-jetson@192.168.1.24}"
PUBKEY="$HOME/.ssh/kovara_jetson.pub"
KEY="$HOME/.ssh/kovara_jetson"

[ -f "$PUBKEY" ] || { ssh-keygen -t ed25519 -f "$KEY" -N "" -C "kovara-core"; }

ASKPASS="$(mktemp /tmp/kovara-askpass.XXXXXX.sh)"
cleanup() { rm -f "$ASKPASS"; }
trap cleanup EXIT INT TERM
printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$KOVARA_SSH_PASS"\n' > "$ASKPASS"
chmod 700 "$ASKPASS"

read -rsp "Password SSH per $HOST: " KOVARA_SSH_PASS
echo
export KOVARA_SSH_PASS

PUBKEY_CONTENT="$(cat "$PUBKEY")"

SSH_ASKPASS="$ASKPASS" SSH_ASKPASS_REQUIRE=force setsid ssh \
  -o StrictHostKeyChecking=accept-new \
  -o PreferredAuthentications=password \
  -o PubkeyAuthentication=no \
  "$HOST" "install -d -m 700 \$HOME/.ssh; touch \$HOME/.ssh/authorized_keys; chmod 600 \$HOME/.ssh/authorized_keys; grep -qxF '$PUBKEY_CONTENT' \$HOME/.ssh/authorized_keys || echo '$PUBKEY_CONTENT' >> \$HOME/.ssh/authorized_keys; echo CHIAVE_INSTALLATA" < /dev/null

unset KOVARA_SSH_PASS

echo
echo "=== verifica senza password (BatchMode) ==="
ssh -o BatchMode=yes -o ConnectTimeout=8 "$HOST" '
  echo "auth        : OK a chiave"
  echo "host        : $(uname -n) $(uname -m)"
  echo "ram         : $(free -m | awk "/^Mem:/{print \$2\" MB totali, \$7 MB disponibili\"}")"
  echo "disk /home  : $(df -m /home | awk "NR==2{print \$4\" MB liberi\"}")"
  echo "cmake       : $(command -v cmake || echo ASSENTE)"
  echo "g++         : $(command -v g++ || echo ASSENTE)"
  echo "git         : $(command -v git || echo ASSENTE)"
  echo "llama-swap  : $(systemctl is-active llama-swap.service 2>/dev/null || echo sconosciuto)"
  echo "embed 8081  : $(systemctl is-active llama-embed.service 2>/dev/null || echo sconosciuto)"
'
