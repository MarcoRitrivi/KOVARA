#!/usr/bin/env bash
# Installa la chiave pubblica KOVARA sul nodo Core (marco-raspPy, 192.168.1.16).
# Dopo questo passo, ogni operazione sul Core (deploy, pytest, restart del service)
# avviene a chiave, senza password in comandi, file o history.
#
# ESEGUIRE QUESTO SCRIPT TUO, in un terminale interattivo (o qui con il prefisso '!'):
#   !bash scripts/raspberry_setup_key.sh
#
# Perche' tuo e non mio: la password viene letta con `read -rs` e usata solo
# dall'ambiente di questo processo. Se la digitassi io in una chiamata bash,
# finirebbe nel log della sessione e nello shell history. E' lo stesso metodo
# gia' usato per la Jetson (scripts/jetson_setup_key.sh).
#
# OpenSSH >= 8.4 serve per SSH_ASKPASS_REQUIRE=force.
set -euo pipefail

HOST="${1:-marco@192.168.1.16}"
PUBKEY="$HOME/.ssh/kovara_core.pub"
KEY="$HOME/.ssh/kovara_core"

if [ ! -f "$PUBKEY" ]; then
  ssh-keygen -t ed25519 -f "$KEY" -N "" -C "kovara-core-node"
fi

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
  echo "auth   : OK a chiave"
  echo "host   : $(uname -n) $(uname -m)"
  echo "ram    : $(free -m | awk "/^Mem:/{print \$2\" MB totali, \$7 MB disponibili\"}")"
  echo "repo   : $([ -d $HOME/KOVARA/.venv ] && echo ".venv presente" || echo ".venv ASSENTE") in $HOME/KOVARA"
  echo "core   : $(systemctl is-active kovara-core.service 2>/dev/null || echo sconosciuto)"
'
