#!/usr/bin/env bash
# Sincronizza le doc dal branch main al branch gh-pages (il sito pubblicato).
#
#   bash scripts/sync_docs_to_pages.sh --check    # solo confronto, nessuna scrittura
#   bash scripts/sync_docs_to_pages.sh --apply    # copia + commit su gh-pages (nessun push)
#   bash scripts/sync_docs_to_pages.sh --push     # copia + commit + push gh-pages
#
# Scelta dichiarata (2026-11-28): NON vengono pubblicate
#   docs/OPERATIONS.md  docs/REMOTE_PI_NODE.md
# perche' contengono IP della LAN, hostname dei nodi, porte e dettagli di autenticazione.
# Sono file di un repo pubblico, ma sul sito Pages finiscono nei motori di ricerca.
#
# Il token non compare qui ne' negli argomenti: git lo chiede al prompt o lo prende
# da credential.helper.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE="${1:---check}"
BRANCH_PAGES="gh-pages"
SITE="https://marcoritrivi.github.io/KOVARA"

DOC_PUBLIC=(
  ARCHITECTURE.md BENCHMARK.md CHANGELOG.md FLUX_IMAGE.md INSTALLATION.md
  INSTALLATION_PLAN.md MEASURED.md MODELS.md ROLLBACK.md STATUS.md TESTS.md
)
DOC_PRIVATE=(OPERATIONS.md REMOTE_PI_NODE.md)      # pubblicati SOLO come pagine del repo
PAGES_ONLY=(PUBLISHING.md)                          # esistono solo su gh-pages: mai sovrascrivere

WT="$(mktemp -d /tmp/kovara-pages-XXXXXX)"
cleanup() { git -C "$REPO_DIR" worktree remove --force "$WT" 2>/dev/null || rm -rf "$WT"; }
trap cleanup EXIT

cd "$REPO_DIR"
if [ "$(git status --porcelain | wc -l)" -ne 0 ]; then
  if [ "$MODE" = "--check" ]; then
    echo "NOTA: working tree di main sporco: il confronto usa i file gia' committati su main?"
    echo "      NO - legge i file attuali nella cartella. Nessun commit viene fatto in --check."
  else
    echo "ERRORE: working tree di main sporco; prima committa o ripulisci." >&2
    exit 1
  fi
fi

git worktree add -q "$WT" "$BRANCH_PAGES"

sha_of() { sha256sum "$1" | cut -c1-12; }   # hash del CONTENUTO, non dell'uscita di sha256sum
echo "=== confronto main -> $BRANCH_PAGES ==="
drift=0
for f in "${DOC_PUBLIC[@]}"; do
  if [ ! -f "docs/$f" ]; then
    echo "  MANCANTE su main   docs/$f"; drift=$((drift+1)); continue
  fi
  a=$(sha_of "docs/$f")
  if [ -f "$WT/docs/$f" ]; then
    b=$(sha_of "$WT/docs/$f")
  else
    b="inesistente"
  fi
  if [ "$a" = "$b" ]; then
    echo "  uguale             docs/$f"
  else
    echo "  DIVERSE            docs/$f   main=$a pages=$b"; drift=$((drift+1))
  fi
done

echo "=== esclusione dichiarata (non pubblicate) ==="
for f in "${DOC_PRIVATE[@]}"; do
  inpages="no"
  [ -f "$WT/docs/$f" ] && inpages="SI'"
  echo "  $f  -> Pages: $inpages  (previsto: no)"
done

echo "=== doc non dichiarate su main ==="
undeclared=0
for f in docs/*.md; do
  name="$(basename "$f")"
  found=0
  for g in "${DOC_PUBLIC[@]}" "${DOC_PRIVATE[@]}"; do [ "$name" = "$g" ] && found=1; done
  if [ "$found" = "0" ]; then
    echo "  NUOVA  docs/$name: decidere se pubblicarla (aggiungerla a DOC_PUBLIC o DOC_PRIVATE)"
    undeclared=$((undeclared+1))
  fi
done
if [ "$undeclared" = "0" ]; then echo "  (nessuna)"; fi
drift=$((drift+undeclared))

echo "=== file conservati solo su Pages ==="
for f in "${PAGES_ONLY[@]}"; do
  [ -f "$WT/docs/$f" ] && echo "  intatto  docs/$f" || echo "  assente  docs/$f"
done

if [ "$MODE" = "--check" ]; then
  echo "esito: $drift differenze, nessuna scrittura"
  exit 0
fi

if [ "$drift" = "0" ]; then
  echo "esito: niente da copiare"
  exit 0
fi

for f in "${DOC_PUBLIC[@]}"; do
  [ -f "docs/$f" ] || continue
  a=$(sha_of "docs/$f"); b=""; [ -f "$WT/docs/$f" ] && b=$(sha_of "$WT/docs/$f")
  [ "$a" = "$b" ] && continue
  cp "docs/$f" "$WT/docs/$f"
  echo "copiato  docs/$f ($(wc -c <"docs/$f") b)"
done

git -C "$WT" add -A
if git -C "$WT" diff --cached --quiet; then
  echo "esito: nessun cambiamento da committare"
  exit 0
fi
git -C "$WT" commit -q -m "docs pubblicate: sincronizzate dal branch main ($(date -u +%Y-%m-%d))"
echo "commitato su $BRANCH_PAGES: $(git -C "$WT" log -1 --oneline)"

if [ "$MODE" = "--push" ]; then
  GIT_TERMINAL_PROMPT=0 git -C "$WT" push origin "$BRANCH_PAGES"
  echo "push eseguito; attesa deploy Pages..."
  sleep 25
  ok=0
  for f in "${DOC_PUBLIC[@]}"; do
    code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 15 "$SITE/docs/$f" || echo 000)
    [ "$code" = "200" ] && ok=$((ok+1))
    echo "  $code  $SITE/docs/$f"
  done
  echo "esito: $ok/${#DOC_PUBLIC[@]} doc raggiungibili sul sito"
else
  echo "commit locale su $BRANCH_PAGES: push non fatto (usa --push)"
fi
