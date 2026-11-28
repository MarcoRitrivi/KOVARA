#!/usr/bin/env bash
# Porta le modifiche del Core dal nodo di sviluppo (desktop) al nodo che esegue il
# servizio (marco-raspPy, 192.168.1.16), poi esegue la suite LI' con il .venv reale.
#
#   bash scripts/deploy_core.sh --diff       # solo confronto, nessuna scrittura
#   bash scripts/deploy_core.sh --deploy     # backup remoto + rsync + pytest remoto
#   bash scripts/deploy_core.sh --test       # solo pytest remoto
#
# Cose che NON tocca mai: data/ (DB, chiavi, TLS, sessioni), .venv, config/.env.local.
# Il riavvio del servizio non viene fatto qui: `systemctl restart kovara-core.service`
# richiede root sul Raspberry e va eseguito dall'operatore (il comando esatto viene
# stampato alla fine).
set -euo pipefail

HOST="${KOVARA_CORE_SSH:-marco@192.168.1.16}"
REMOTE_DIR="${KOVARA_REMOTE_DIR:-/home/marco/KOVARA}"
LOCAL_DIR="${LOCAL_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
MODE="${1:---diff}"
# Nota di sicurezza: README.md, STATO.md e docs/ NON vengono sincronizzati. Il
# Raspberry e' l'unico albero con git (HEAD 4252883) e li ha piu' recenti del
# desktop, che non e' un repo: sovrascriverli cancellerebbe cronache verificata.
# Se va allineata la documentazione, si fa sul Raspberry con git, non qui.
# config/experts.json viene incluso perche' il Core lo legge e non lo riscrive
# (unico uso in core/config.py:150, in lettura). Lo stato runtime della registry
# sta in data/, quindi sincronizzarlo non cancella nulla di runtime.
PATHS=(core tests scripts config/experts.json config/jetson systemd pytest.ini requirements.txt)

ssh_ok() {
  ssh -o BatchMode=yes -o ConnectTimeout=8 "$HOST" 'echo ok' >/dev/null 2>&1
}

if ! ssh_ok; then
  echo "ERRORE: senza chiave SSH verso $HOST non posso fare nulla."
  echo "Esegui prima (la password la digiti tu, non finisce nei comandi):"
  echo "  !bash scripts/raspberry_setup_key.sh"
  exit 1
fi

echo "=== nodo remoto ==="
ssh -o BatchMode=yes "$HOST" "
  echo 'host        : '\$(uname -n)
  echo 'dir         : $REMOTE_DIR'
  echo '.venv       : '\$([ -d $REMOTE_DIR/.venv ] && echo presente || echo ASSENTE)
  echo 'core service: '\$(systemctl is-active kovara-core.service 2>/dev/null || echo sconosciuto)
  echo 'git HEAD    : '\$(cd $REMOTE_DIR 2>/dev/null && git rev-parse --short HEAD 2>/dev/null || echo 'nessun repo git')
  echo 'ram disp.   : '\$(free -m | awk '/^Mem:/{print \$7\" MB\"}')
"

rsync_common=(-aiR --exclude='.venv' --exclude='data' --exclude='.git' --exclude='__pycache__'
              --exclude='*.pyc' --exclude='config/.env.local' --exclude='.pi')

# -R (--relative) e' obbligatorio: senza, `rsync local/config/experts.json host:DIR/`
# scrive DIR/experts.json. Misurato il 2026-11-26: il deploy aveva creato
# KOVARA/experts.json e KOVARA/jetson/swap.yaml fuori posto, e config/ non veniva
# aggiornato (da qui i test remoti falliti con KeyError 'image').
run_rsync() {
  ( cd "$LOCAL_DIR" && rsync "${rsync_common[@]}" "$@" "$HOST:$REMOTE_DIR/" )
}

case "$MODE" in
  --diff)
    echo
    echo "=== anteprima (nessuna scrittura) ==="
    for p in "${PATHS[@]}"; do
      [ -e "$LOCAL_DIR/$p" ] || continue
      run_rsync --dry-run "$p" 2>/dev/null || true
    done
    ;;
  --test)
    :
    ;;
  --deploy)
    stamp=$(date +%Y%m%d-%H%M%S)
    echo
    echo "=== backup remoto di core/ prima di scrivere ==="
    ssh -o BatchMode=yes "$HOST" "mkdir -p $REMOTE_DIR/data/backups-predeploy && cp -a $REMOTE_DIR/core $REMOTE_DIR/data/backups-predeploy/core-$stamp && echo 'backup: $REMOTE_DIR/data/backups-predeploy/core-$stamp'"
    echo
    echo "=== sync ==="
    for p in "${PATHS[@]}"; do
      [ -e "$LOCAL_DIR/$p" ] || continue
      run_rsync "$p"
    done
    ;;
  *)
    echo "modalita' sconosciuta: $MODE (--diff|--deploy|--test)"; exit 2 ;;
esac

echo
# Con `-q` pytest 9.2 non stampa la riga 'N passed' (misurato sul nodo Core): il
# conteggio spariva e il deploy sembrava senza esito. Qui si usa l'output normale
# e si dichiara anche il codice di uscita reale del processo.
TEST_OUT=$(ssh -o BatchMode=yes "$HOST" "cd $REMOTE_DIR && .venv/bin/python -m pytest --tb=short 2>&1 | tail -6; echo EXIT=\${PIPESTATUS[0]}")
echo "=== suite pytest sul nodo Core (.venv reale) ==="
printf '%s\n' "$TEST_OUT"
case "$TEST_OUT" in
  *"EXIT=0"*) echo "esito reale: suite completata (exit 0)" ;;
  *) echo "esito reale: SUITE FALLITA (exit diverso da 0)"; exit 1 ;;
esac

cat <<EOF

=== prossimo passo (root sul Raspberry, lo esegui tu) ===
  ssh -t $HOST 'sudo systemctl restart kovara-core.service && systemctl status kovara-core.service --no-pager | head -8'
  # verifica del servizio dopo il restart:
  ssh -o BatchMode=yes $HOST 'curl -sk https://127.0.0.1:8082/health'
EOF
