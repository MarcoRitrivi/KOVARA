#!/usr/bin/env bash
# Verifica reale del trasporto usato da kovara-extension (https/http auto-rilevati).
# Esegue il codice REALE dell'estensione installata con node, in una cartella temporanea
# isolata (node_modules e data collegati per symlink, nessun file scritto nel progetto).
#
# Uso:
#   bash scripts/verify_extension_transport.sh              # 3 scenari di trasporto
#   bash scripts/verify_extension_transport.sh --with-task  # aggiunge un task code reale
set -uo pipefail

PROGETTO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="${HOME}/.pi/agent/extensions/kovara-extension/index.ts"
PY="${PROGETTO}/.venv/bin/python"
PI_MODULES="$(ls -d "${HOME}/.pi/agent/install/releases/"*/node_modules 2>/dev/null | sort | tail -1)"
WITH_TASK=0
[ "${1:-}" = "--with-task" ] && WITH_TASK=1

# Il Core non gira piu' sul desktop: il nodo attivo e' marco-raspPy. Prima questo
# script assumeva 127.0.0.1:8082 (Core locale) e le sue verifiche non avevano piu'
# un servizio da controllare.
CORE_HOST="${KOVARA_VERIFY_HOST:-192.168.1.16}"
CORE_BASE="https://${CORE_HOST}:8082"
CORE_BASE_HTTP="http://${CORE_HOST}:8082"
export KOVARA_VERIFY_HTTP_URL="$CORE_BASE_HTTP"
export KOVARA_EXPECT_URL="$CORE_BASE"

TMP="$(mktemp -d /tmp/kovara-ext-verify.XXXXXX)"
trap 'rm -rf "${TMP}"' EXIT
PASS=0
FAIL=0

check() { # check <label> <osservato> <atteso>
  if [ "$2" = "$3" ]; then
    echo "  OK   $1 = $2"
    PASS=$((PASS+1))
  else
    echo "  FALLITA $1: atteso '$3', osservato '$2'"
    FAIL=$((FAIL+1))
  fi
}

jget() { # jget <json> <chiave>  (scalari stampati come testo, liste/oggetti come JSON)
  printf '%s' "$1" | "${PY}" -c '
import json, sys
d = json.load(sys.stdin)
v = d.get(sys.argv[1])
if v is None:
    print("null")
elif isinstance(v, bool):
    print("true" if v else "false")
elif isinstance(v, (list, dict)):
    print(json.dumps(v))
else:
    print(v)
' "$2"
}

jlen() { # jlen <json> <chiave>  (numero di elementi di una lista)
  printf '%s' "$1" | "${PY}" -c '
import json, sys
v = json.load(sys.stdin).get(sys.argv[1])
print(len(v) if isinstance(v, list) else 0)
' "$2"
}

[ -f "${SRC}" ] || { echo "estensione non installata: ${SRC} (bash scripts/install_extension.sh)"; exit 1; }
[ -d "${PI_MODULES}" ] || { echo "node_modules di Pi non trovato"; exit 1; }
[ -f "${PY}" ] || { echo "venv non trovato: ${PY}"; exit 1; }

# Porta SENZA servizio per gli scenari 'trasporto rotto'. Misurato: una preview locale
# era finita sulla 8099 e rispondeva 404, quindi lo scenario sembrava funzionante e le
# verifiche su 'candidati'/'tentativi' fallivano per motivo falso. Qui la porta libera
# viene scelta e dichiarata.
if [ -z "${KOVARA_VERIFY_DEAD_PORT:-}" ]; then
  for p in 8099 8077 8076 8075 8074; do
    if ! ss -ltn 2>/dev/null | grep -q ":${p} "; then export KOVARA_VERIFY_DEAD_PORT="$p"; break; fi
  done
fi
export KOVARA_VERIFY_DEAD_PORT="${KOVARA_VERIFY_DEAD_PORT:-8099}"
export KOVARA_VERIFY_DEAD_URL="http://127.0.0.1:${KOVARA_VERIFY_DEAD_PORT}"
DEAD_URL="${KOVARA_VERIFY_DEAD_URL}"
echo "porta morta usata per gli scenari di trasporto: ${DEAD_URL}"

ln -s "${PI_MODULES}" "${TMP}/node_modules"
ln -s "${PROGETTO}/data" "${TMP}/data"
cp "${SRC}" "${TMP}/index.ts"

cat > "${TMP}/prova.mjs" <<'MJS'
// Un processo per scenario: una sessione Pi = una sola cache del trasporto.
import { callCore, coreBase, describeCoreUrl, resolveApiKey, readLocalFile, buildTaskBody } from "./index.ts";

const scenario = process.argv[2] ?? "url_explicit";
// KOVARA_CORE_URL risulta ESPORTATA da ~/.bashrc e ~/.profile (misurato: riga 122
// di .bashrc). Lo scenario 'default' di questo script quindi NON provava piu'
// l'auto-rilevamento: usava l'URL esplicita senza dirlo.
if (scenario === "url_explicit") process.env.KOVARA_CORE_URL = process.env.KOVARA_EXPECT_URL;
if (scenario === "auto_rilevamento") delete process.env.KOVARA_CORE_URL;
if (scenario === "override_http") process.env.KOVARA_CORE_URL = process.env.KOVARA_VERIFY_HTTP_URL;
if (scenario === "porta_morta") process.env.KOVARA_CORE_URL = process.env.KOVARA_VERIFY_DEAD_URL;
if (scenario === "core_assente") {
  process.env.KOVARA_PORT = process.env.KOVARA_VERIFY_DEAD_PORT;   // porta senza servizio in ascolto
  process.env.KOVARA_TLS_CA_FILE = "/tmp/inesistente.crt"; // nessun CA: resta solo http
  delete process.env.KOVARA_CORE_URL;
}

const key = resolveApiKey();
const health = await callCore("/health", { timeoutMs: 6000 });
const out = {
  scenario,
  chiave_fonte: key ? key.source : "assente",
  health_ok: health.ok,
  health_status: health.status,
  core_base: await coreBase(),
  descrizione: await describeCoreUrl(),
  candidati: health.data.candidates ?? null,
  tentativi: health.data.attempts ?? null,
  errore: health.error ?? null,
};

if (scenario === "url_explicit") {
  // Lettura file locale: e' il percorso di kovara_memory_store con 'file'
  out.lettura_ok = false;
  try {
    const testo = await readLocalFile("index.ts");
    out.lettura_ok = testo.includes("kovara-extension");
  } catch (e) {
    out.lettura_ok = false;
    out.lettura_errore = String(e);
  }
  out.lettura_fallita_dichiarata = false;
  try {
    await readLocalFile("/tmp/kovara-insistente.txt");
  } catch {
    out.lettura_fallita_dichiarata = true;
  }
  const experts = await callCore("/experts?refresh=false", { timeoutMs: 30000 });
  const stats = await callCore("/memory/stats", { timeoutMs: 15000 });
  const preview = await callCore("/router/preview", {
    method: "POST",
    body: { kind: "code", expert: null, requires_image: false },
    timeoutMs: 20000,
  });
  out.experts_status = experts.status;
  out.experti = Object.keys(experts.data.experts ?? {}).length;
  out.memory_stats_status = stats.status;
  out.router_status = preview.status;
  out.router_chosen = preview.data?.chosen ?? null;
  // POST senza body: e' il percorso di kovara_memory_search (metodo non deducibile dal body)
  const search = await callCore(`/memory/search?query=${encodeURIComponent("backup")}&limit=3`, {
    method: "POST",
    timeoutMs: 25000,
  });
  out.search_status = search.status;
  out.search_mode = search.data?.mode ?? null;
  out.search_error = search.error ?? null;
  if (process.argv[3] === "--with-task") {
    // Stesso percorso di kovara_run_task: creazione + consultazione fino a completamento
    const task = await callCore("/tasks", {
      method: "POST",
      body: { kind: "code", prompt: "verifica trasporto: rispondi esattamente OK", max_tokens: 60, priority: 9 },
      timeoutMs: 30000,
    });
    out.task_status = task.status;
    out.task_id = task.data?.task?.id ?? null;
    const deadline = Date.now() + 120000;
    let current = task.data?.task ?? null;
    while (current && Date.now() < deadline && !["completed", "failed", "cancelled"].includes(current.status)) {
      await new Promise((r) => setTimeout(r, 2000));
      const poll = await callCore(`/tasks/${task.data?.task?.id}`, { timeoutMs: 15000 });
      current = poll.data?.task ?? null;
    }
    out.task_state = current?.status ?? "nessuno";
    out.task_expert = current?.expert ?? null;
    out.task_content = String(JSON.parse(current?.result ?? "{}").content ?? "").slice(0, 60);
  }
}

if (scenario === "image_gate") {
  // kind=image non ha fallback testuale: va verificato che il Core non accetti
  // il task con un esperto di completamento quando sd-server non e' raggiungibile.
  const body = buildTaskBody({ kind: "image", prompt: "verifica trasporto: un quadrato blu" });
  out.image_body = body;
  const task = await callCore("/tasks", { method: "POST", body, timeoutMs: 30000 });
  out.image_gate_status = task.status;
  out.image_gate_errore = task.data?.detail ?? task.error ?? null;
  out.image_gate_task_id = task.data?.task?.id ?? null;
  out.image_gate_esperto = task.data?.task?.expert ?? null;
}

console.log(JSON.stringify(out));
MJS

cd "${TMP}" || exit 1
NODE="node --experimental-strip-types"

cat > "${TMP}/prova_body.mjs" <<'BODY'
// Verifica pura di buildTaskBody: nessun accesso alla rete.
import { buildTaskBody, readLocalImage } from "./index.ts";
const minimo = buildTaskBody({ kind: "image", prompt: "x" });
const completo = buildTaskBody({ kind: "image", prompt: "x", steps: 24, cfg_scale: 5.5, width: 768, height: 512, seed: 42, count: 2, negative_prompt: "basso" });
const code = buildTaskBody({ kind: "code", prompt: "x" });
const web = buildTaskBody({ kind: "web", prompt: "x" });
const webBudget = buildTaskBody({ kind: "web", prompt: "x", max_tokens: 300 });
const conB64 = buildTaskBody({ kind: "web", prompt: "x", image_b64: "QUJD" });
let immagineLocale = { ok: false, bytes: 0 };
try {
  const letto = await readLocalImage("index.ts");
  immagineLocale = { ok: letto.b64.length > 0 && letto.bytes > 0, bytes: letto.bytes };
} catch (e) { immagineLocale = { ok: false, errore: String(e) }; }
let immagineAssente = false;
try { await readLocalImage("/tmp/kovara-insistente.png"); } catch { immagineAssente = true; }
console.log(JSON.stringify({
  minimo_chiavi: Object.keys(minimo).sort().join(","),
  minimo_ha_generativi: ["steps", "cfg_scale", "width", "height", "seed", "count", "negative_prompt"].some((k) => k in minimo),
  completo_generativi: JSON.stringify({ steps: completo.steps, cfg: completo.cfg_scale, w: completo.width, h: completo.height, seed: completo.seed, count: completo.count, neg: completo.negative_prompt }),
  max_tokens_non_dichiarato: "max_tokens" in code ? "presente" : "assente",
  max_tokens_dichiarato_passato: webBudget.max_tokens,
  web_ha_image_path: "image_path" in web,
  image_b64_passato: conB64.image_b64 === "QUJD",
  lettura_immagine_locale: immagineLocale.ok,
  lettura_immagine_assente_dichiarata: immagineAssente,
  default_priority: code.priority,
  code_ha_image_path: "image_path" in code,
}));
BODY

echo "=== 1. URL esplicita del nodo Core (come la usa la sessione Pi) ==="
D="$($NODE prova.mjs url_explicit)"
echo "  ${D}"
check "chiave da file sessione" "$(jget "$D" chiave_fonte)" "file"
check "health ok" "$(jget "$D" health_ok)" "true"
check "health status" "$(jget "$D" health_status)" "200"
check "trasporto scelto" "$(jget "$D" core_base)" "$CORE_BASE"
check "/experts status" "$(jget "$D" experts_status)" "200"
check "/memory/stats status" "$(jget "$D" memory_stats_status)" "200"
check "/router/preview status" "$(jget "$D" router_status)" "200"
check "POST senza body (/memory/search) accettato" "$(jget "$D" search_status)" "200"
check "mode di ricerca dichiarato" "$([ "$(jget "$D" search_mode)" != "null" ] && echo si || echo no)" "si"
check "lettura file locale (path di kovara_memory_store)" "$(jget "$D" lettura_ok)" "true"
check "file inesistente: errore dichiarato" "$(jget "$D" lettura_fallita_dichiarata)" "true"

echo "=== 2. auto-rilevamento senza KOVARA_CORE_URL: il Core remoto NON si trova ==="
U="$($NODE prova.mjs auto_rilevamento)"
echo "  ${U}"
check "health fallita (Core non locale)" "$(jget "$U" health_ok)" "false"
check "candidati dichiarati (https+http, CA presente)" "$(jlen "$U" candidati)" "2"
check "tentativi elencati" "$(jlen "$U" tentativi)" "2"
check "nessun trasporto scelto" "$(jget "$U" core_base)" "https://127.0.0.1:8082"

echo "=== 3. override KOVARA_CORE_URL=http://... (voluto dall'operatore, Core in https) ==="
O="$($NODE prova.mjs override_http)"
echo "  ${O}"
check "override rispettato (base http)" "$(jget "$O" core_base)" "$CORE_BASE_HTTP"
check "health fallita su http" "$(jget "$O" health_ok)" "false"

echo "=== 4. URL esplicita su porta senza servizio ==="
M="$($NODE prova.mjs porta_morta)"
echo "  ${M}"
check "base = URL esplicita" "$(jget "$M" core_base)" "$DEAD_URL"
check "health fallita" "$(jget "$M" health_ok)" "false"
check "l'errore dichiara l'URL tentato" "$([ "$(jget "$M" errore | grep -c "127.0.0.1:${KOVARA_VERIFY_DEAD_PORT}")" -gt 0 ] && echo si || echo no)" "si"

echo "=== 5. core assente in auto-rilevamento (porta ${KOVARA_VERIFY_DEAD_PORT}, nessun CA): 1 solo candidato ==="
A="$($NODE prova.mjs core_assente)"
echo "  ${A}"
check "nessun trasporto raggiungibile" "$(jget "$A" health_ok)" "false"
check "candidati senza CA (solo http)" "$(jlen "$A" candidati)" "1"
check "tentativi dichiarati" "$(jlen "$A" tentativi)" "1"
check "errore elenca i tentativi" "$([ "$(jget "$A" errore | grep -c 'candidati provati')" -gt 0 ] && echo si || echo no)" "si"

echo "=== 6. corpo della POST /tasks costruito da buildTaskBody (pure, senza rete) ==="
B="$($NODE prova_body.mjs)"
echo "  ${B}"
check "nessun parametro generativo quando non dichiarato" "$(jget "$B" minimo_ha_generativi)" "false"
check "parametri generativi passati quando dichiarati" "$(jget "$B" completo_generativi)" '{"steps":24,"cfg":5.5,"w":768,"h":512,"seed":42,"count":2,"neg":"basso"}'
check "default max_tokens NON dichiarato dal client (decide il Core per kind)" "$(jget "$B" max_tokens_non_dichiarato)" "assente"
check "max_tokens dichiarato dal client arriva al Core" "$(jget "$B" max_tokens_dichiarato_passato)" "300"
check "kind=web arriva con image_path nel corpo" "$(jget "$B" web_ha_image_path)" "true"
check "image_b64 passa al Core" "$(jget "$B" image_b64_passato)" "true"
check "lettura immagine locale (base64 da file del nodo Pi)" "$(jget "$B" lettura_immagine_locale)" "true"
check "immagine locale assente: errore dichiarato" "$(jget "$B" lettura_immagine_assente_dichiarata)" "true"
check "default priority dichiarata dal client" "$(jget "$B" default_priority)" "5"
check "image_path sempre nel corpo (usato da vision/ocr)" "$(jget "$B" code_ha_image_path)" "true"

echo "=== 7. gate kind=image sul Core reale (fallback testuale non ammesso) ==="
I="$($NODE prova.mjs image_gate)"
echo "  ${I}"
ST="$(jget "$I" image_gate_status)"
if [ "$ST" = "409" ] || [ "$ST" = "200" ]; then
  echo "  OK   kind=image giunge al Core (HTTP $ST)"
  PASS=$((PASS+1))
else
  echo "  FALLITA kind=image: HTTP $ST (atteso 409 senza esperto, o 200 con esperto immagine attivo)"
  FAIL=$((FAIL+1))
fi
if [ "$ST" = "409" ]; then
  check "409 dichiara il motivo legato a image" "$([ "$(jget "$I" image_gate_errore | grep -c image)" -gt 0 ] && echo si || echo no)" "si"
  check "nessun esperto testuale assegnato al task" "$(jget "$I" image_gate_esperto)" "null"
fi

if [ "${WITH_TASK}" = "1" ]; then
  echo "=== 4. task code reale tramite il client dell'estensione ==="
  T="$($NODE prova.mjs default --with-task)"
  echo "  ${T}"
  check "POST /tasks accettato" "$(jget "$T" task_status)" "200"
  check "task creato" "$([ "$(jget "$T" task_id)" != "null" ] && echo si || echo no)" "si"
  check "task completato (path di kovara_run_task)" "$(jget "$T" task_state)" "completed"
  echo "  contenuto restituito: $(jget "$T" task_content) (esperto $(jget "$T" task_expert))"
fi

echo "-----"
echo "trasporto estensione: ${PASS} verifiche passate, ${FAIL} fallite"
[ "${FAIL}" -eq 0 ] || exit 1
