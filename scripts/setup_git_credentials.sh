#!/usr/bin/env bash
# Salva le credenziali HTTPS di GitHub in ~/.git-credentials senza farle mai
# comparire nel comando, nella history della shell, nei log o in questo file.
#
#   bash scripts/setup_git_credentials.sh              # chiede username + token
#   bash scripts/setup_git_credentials.sh --verify     # solo verifica, nessuna scrittura
#   bash scripts/setup_git_credentials.sh --remove     # togli la voce github.com dal file
#
# Il token viene letto con `read -s` (nessun eco, nessuna history) e scritto
# percent-encoded in ~/.git-credentials con permessi 600. Il file resta in
# chiaro: e' il comportamento di `credential.helper store`. Se serve qualcosa
# di piu' robusto, usa un helper con libsecret oppure una chiave SSH.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE="${1:---write}"
CRED="${HOME}/.git-credentials"
ORIGIN_URL="${KOVARA_GIT_ORIGIN:-https://github.com/MarcoRitrivi/KOVARA.git}"

cd "$REPO_DIR"

senza_github() {
  # riscrive il file tenendo tutto tranne le voci github.com
  if [ -f "$CRED" ]; then
    grep -v 'github\.com' "$CRED" > "${CRED}.tmp" || true
    mv "${CRED}.tmp" "$CRED"
    chmod 600 "$CRED"
  fi
}

verifica() {
  echo "=== verifica autenticazione (solo lettura, nessuna scrittura sul remoto) ==="
  local probe
  probe="$(GIT_TERMINAL_PROMPT=0 timeout 40 git push --dry-run origin main 2>&1 || true)"
  if grep -qiE 'authentication|could not read|403|Invalid token|Support for password' <<< "$probe"; then
    echo "esito: AUTENTICAZIONE FALLITA. Prime righe (eventuali segreti nel messaggio non vengono stampati oltre a queste):"
    head -4 <<< "$probe" | sed 's/^/  /'
    echo "Cose da controllare:"
    echo "  - il token e' valido e non scaduto (https://github.com/settings/tokens)"
    echo "  - token classic: scope 'repo' spuntato"
    echo "  - token fine-grained: Repository access comprende KOVARA e Contents = Read and write"
    echo "  - il token appartiene all'account che puo' scrivere su MarcoRitrivi/KOVARA"
    return 1
  fi
  echo "esito: autenticazione accettata (dry-run: nessuna modifica remota)."
  head -4 <<< "$probe" | sed 's/^/  /'
  return 0
}

case "$MODE" in
  --verify)
    [ -f "$CRED" ] || { echo "ERRORE: $CRED non esiste. Esegui senza argomenti."; exit 1; }
    echo "credenziali presenti: $(grep -c 'github\.com' "$CRED") voce/i github.com in $CRED (permessi $(stat -c %a "$CRED"))"
    verifica
    ;;
  --remove)
    senza_github
    if [ -f "$CRED" ]; then
      echo "voci github.com rimaste in $CRED: $(grep -c 'github\.com' "$CRED" || echo 0)"
    else
      echo "nessun file $CRED: nulla da rimuovere"
    fi
    ;;
  --write)
    echo "Username e token vengono letti da tastiera con eco disattivato:"
    echo "nessuno di essi finisce nel comando, nella history o nei log."
    read -rp "username GitHub: " GIT_USER
    read -rsp "token GitHub (eco disattivato): " GIT_TOKEN
    echo
    if [ -z "$GIT_TOKEN" ]; then echo "ERRORE: token vuoto, nessuna scrittura."; exit 1; fi
    ENC="$(python3 -c 'import sys,urllib.parse; sys.stdout.write(urllib.parse.quote(sys.argv[1], safe=""))' "$GIT_TOKEN")"
    GIT_TOKEN=""
    umask 077
    senza_github
    printf 'https://%s:%s@github.com\n' "$GIT_USER" "$ENC" >> "$CRED"
    chmod 600 "$CRED"
    GIT_USER=""
    ENC=""
    echo "salvato: 1 voce github.com in $CRED (permessi $(stat -c %a "$CRED"))"
    verifica
    ;;
  *)
    echo "modalita' sconosciuta: $MODE (usa --write, --verify o --remove)"
    exit 1
    ;;
esac
