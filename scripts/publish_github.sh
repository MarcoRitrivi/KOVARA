#!/usr/bin/env bash
# Pubblica KOVARA su GitHub dal nodo di sviluppo (desktop).
#
#   bash scripts/publish_github.sh --check    # sola verifica, nessun push
#   bash scripts/publish_github.sh            # push con --force-with-lease
#   bash scripts/publish_github.sh --merge    # mantiene il commit placeholder: fetch + merge + push
#
# Il token NON compare mai in questo file, negli argomenti dei comandi, nella
# history della shell o nei log: viene chiesto da git al prompt (username + PAT)
# e salvato da credential.helper in ~/.git-credentials, oppure letto da li' se
# gia' presente. Se preferisci non salvarlo in chiaro, usa un helper piu' sicuro
# (libsecret / GCM) e togli `credential.helper store` dal repo:
#   git config --unset credential.helper
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE="${1:---push}"
ORIGIN_URL="${KOVARA_GIT_ORIGIN:-https://github.com/MarcoRitrivi/KOVARA.git}"
# Placeholder noto del repo remoto: "Initial commit", un solo file README.md da 8 byte.
PLACEHOLDER_HEAD="426e5c648cb4540f0a050ca7e596d69ddc5e5c1e"

cd "$REPO_DIR"

echo "=== stato locale ==="
echo "repo      : $REPO_DIR"
echo "branch    : $(git rev-parse --abbrev-ref HEAD)"
echo "HEAD      : $(git rev-parse --short HEAD)  $(git log -1 --format=%s)"
echo "file      : $(git ls-files | wc -l) versionati, working tree $(git status --porcelain | wc -l) modifiche non committate"
echo "identity  : $(git config user.name) <$(git config user.email)>"
echo "remote    : $(git remote get-url origin 2>/dev/null || echo 'nessun remote')"
echo "auth      : credential.helper=$(git config credential.helper || echo 'nessuno')"

if [ "$(git status --porcelain | wc -l)" -ne 0 ]; then
  echo "ERRORE: ci sono modifiche non committate; prima committa o ripulisci."
  exit 1
fi

if [ "$(git remote get-url origin 2>/dev/null || echo none)" != "$ORIGIN_URL" ]; then
  echo "ERRORE: origin non coincide con $ORIGIN_URL"
  echo "  git remote set-url origin $ORIGIN_URL"
  exit 1
fi

echo
echo "=== stato remoto (solo lettura, non servono credenziali se il repo e' pubblico) ==="
REMOTE_HEAD="$(git ls-remote --heads origin main 2>/dev/null | awk '{print $1}' || true)"
if [ -z "$REMOTE_HEAD" ]; then
  echo "ERRORE: non leggo refs/heads/main su origin. Repo inesistente o accesso negato."
  exit 1
fi
echo "remote main : $REMOTE_HEAD"
git fetch -q origin main 2>/dev/null || true
echo "commit remoto: $(git log --oneline -5 FETCH_HEAD 2>/dev/null || echo 'n/d')"
echo "file nel remoto: $(git ls-tree -r --name-only FETCH_HEAD 2>/dev/null | tr '\n' ' ')"

if [ "$REMOTE_HEAD" != "$PLACEHOLDER_HEAD" ]; then
  echo
  echo "ATTENZIONE: il remoto NON ha piu' il solo commit placeholder ($PLACEHOLDER_HEAD)."
  echo "Un force-with-lease sovrascriverebbe lavoro altrui. Verifica cosa c'e' la':"
  echo "  git fetch origin main && git log --stat origin/main | head -40"
  echo "Se dopo la verifica vuoi procedere comunque: bash scripts/publish_github.sh --force-any"
  exit 1
fi

if [ "$MODE" = "--check" ]; then
  echo
  echo "esito: verifica completata, nessun push eseguito."
  exit 0
fi

echo
if [ -f "$HOME/.git-credentials" ]; then
  echo "credenziali gia' presenti in ~/.git-credentials: git non chiedera' nulla"
else
  echo "Nessuna credenziale salvata: al prompt inserisci username GitHub e un Personal"
  echo "Access Token (scope repo, nessun altro). Con credential.helper store viene"
  echo "salvato in ~/.git-credentials in chiaro, protetto da permessi 600."
fi

echo
case "$MODE" in
  --push)
    echo "=== push --force-with-lease (rifiutato se il remoto e' cambiato) ==="
    git push --force-with-lease -u origin main
    ;;
  --force-any)
    echo "=== push --force-with-lease senza attesa del placeholder ==="
    git push --force-with-lease -u origin main
    ;;
  --merge)
    echo "=== merge del commit placeholder (storia preservata) ==="
    git merge --allow-unrelated-histories -X ours -m "Merge del commit placeholder di origin/main" FETCH_HEAD
    git push -u origin main
    ;;
  *)
    echo "modalita' sconosciuta: $MODE (usa --check, --push, --merge o --force-any)"
    exit 1
    ;;
esac

echo
echo "=== verifica dopo il push ==="
NEW_HEAD="$(git ls-remote --heads origin main | awk '{print $1}')"
LOCAL_HEAD="$(git rev-parse HEAD)"
echo "remote main : $NEW_HEAD"
echo "local  main : $LOCAL_HEAD"
if [ "$NEW_HEAD" = "$LOCAL_HEAD" ]; then
  echo "esito: allineato, il repository remoto contiene questo commit."
else
  echo "esito: Il REMOTO NON coincide con il locale: il push non e' arrivato."
  exit 1
fi
