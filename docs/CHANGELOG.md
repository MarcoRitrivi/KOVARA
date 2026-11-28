# CHANGELOG KOVARA

## 0.7.4 — Sito: il dominio con il refuso e le doc non pubblicate (2026-11-28)

**Problema dichiarato da fuori**: `https://marcoitrivi.github.io/KOVARA/` e' 404 (refuso:
`marcoitrivi` invece di `marcoritrivi`) e risulta gia' linkato da pagine esterne non
modificabili. Misurato: `github.com/marcoitrivi` -> 404, `api.github.com/users/marcoitrivi`
-> 404. L'account non esiste, quindi **non esiste il sottodominio**: nessuna regola nel sito
reale (redirect, CNAME, 404.html) puo' intercettare una richiesta che GitHub scarta prima
di arrivare al repo. Risoluzione adottata: i link sono stati **corretti alla fonte**
dall'operatore (la `r` mancante e' stata aggiunta laddove erano pubblicati). Nessuno account
ne' organizzazione `marcoitrivi` e' stato creato, quindi quel dominio resta 404 per chi ha
un vecchio segnalibro.

**Secondo difetto trovato verificando**: 9 doc di `main` non erano pubblicate sul Pages,
quindi `/KOVARA/docs/STATUS.md` rispondeva 404 **anche sul dominio giusto** (12 misurati:
200 solo ARCHITECTURE, BENCHMARK, MEASURED, PUBLISHING).

**Fatto**:

- `README.md` riga 10: link del sito corretto (`marcoritrivi`).
- `gh-pages`: pubblicate le 8 doc mancanti del subset sicuro + `404.html` con indice della
  doc e rimedio per i percorsi che esistono solo su `main`.
- `scripts/sync_docs_to_pages.sh`: confronto main -> gh-pages per hash del contenuto,
  rilevamento di doc nuove non dichiarate, push con verifica HTTP dopo il deploy.
- `/home/marco/KOVARA-redirect/`: repo trampolino preparato (redirect a 0 s + `rel=canonical`
  + `404.html` di recupero + `verify.py`, 7/7 destinazioni verificate a 200), poi **eliminato**
  perche' non serviva piu': non e' mai stato pushato e non esiste l'account `marcoitrivi`.

**Scelta dichiarata**: `docs/OPERATIONS.md` e `docs/REMOTE_PI_NODE.md` NON sono pubblicate
sul sito. Contengono IP della LAN (`192.168.1.16`, `192.168.1.24`), hostname dei nodi, porte
(`8080`, `8082`) e dettagli di autenticazione (JWT ttl 900 s, comportamento del throttle), e
sul Pages finirebbero indicizzate. Scansione dei docs con valori mascherati: nessun segreto
letterale negli 8 candidati ad alta entropia (sono nomi di file o placeholder tronchi).

**Verifiche viste** (non dedotte dal codice):

| prova | esito |
|---|---|
| `curl` doc dopo il push (2 tentativi, deploy Pages ~25 s) | 12/12 a 200, `docs/STATUS.md` = `text/markdown` 12633 b |
| `curl /KOVARA/docs/OPERATIONS.md` | 404 con corpo del nuovo `404.html` ("Pagina non trovata", "Documentazione pubblicata", "provalo su GitHub") |
| home | 200, 92415 b, invariata |
| `build/check_site.py` sul worktree gh-pages | OK, rc=0 (212 coppie IT/EN, 0 link mancanti) |
| `bash scripts/sync_docs_to_pages.sh --check` | 0 differenze; con prove finte rilevava `DIVERSE` + `NUOVA` |
| dominio del refuso | 404 confermato anche dopo la chiusura: nessun account/organizzazione `marcoitrivi` creato |
| `curl https://marcoritrivi.github.io/KOVARA` senza slash finale | 301 -> `/KOVARA/`, poi 200 (il link corretto funziona anche mal scritto) |

**Lezione dichiarata**: il primo script di sync confrontava l'uscita di `sha256sum` (quindi
anche il percorso del file) invece del contenuto: tutti gli 11 file risultavano "DIVERSE"
anche quando erano identici. Scoperto solo eseguendo il confronto, non rileggendo lo script.


## 0.7.3 — Estensione Pi: `kovara_memory_store` con `file` era rotto (2026-11-25)

Terzo difetto trovato usando la tool, non leggendo il codice: `kovara_memory_store` con `file`
rispondeva `lettura file fallita: readFile is not defined`. `index.ts` usava `await readFile(...)`
ma importava solo `readFileSync`/`statSync` da `node:fs`: il percorso **non era mai stato provato**
(le prove Fase 6 usavano `text`).

**Correzione**: `import { readFile } from "node:fs/promises"` + helper `readLocalFile()` esportato,
così la lettura e' provabile con node senza caricare Pi. `scripts/verify_extension_transport.sh`
aggiunge due verifiche: `lettura file locale (path di kovara_memory_store) = true` e
`file inesistente: errore dichiarato = true` → **20/20** con `--with-task`.

**Lezione dichiarata**: tre difetti dell'estensione (trasporto http, metodo POST senza body,
`readFile` non importato) sono emersi solo **eseguendo le tool dal vivo**, non con i 126 test
pytest (che coprono il Core, non il client Pi). Nessuno dei tre era visible guardando `index.ts`.

## 0.7.2 — Estensione Pi: trasporto https/http auto-rilevato (2026-11-25)

Dopo il riavvio di Pi le tool `kovara_*` restavano irraggiungibili: l'estensione risolveva
`KOVARA_CORE_URL` **all'import** con default `http://127.0.0.1:8082`, mentre il Core serve solo
HTTPS dalla Fase 6. Finche' l'operatore non esportava la variabile, ogni chiamata falliva con
`KOVARA Core non raggiungibile su http://127.0.0.1:8082` (misurato: `curl http://…/health` →
"Empty reply from server", `curl https://…/health` → 200).

**Cambiamento** (`extension/kovara-extension/index.ts`, nessuna modifica nel Core):

- `explicitUrl()` / `candidateUrls()` / `resolveCoreUrl()`: senza `KOVARA_CORE_URL` i candidati sono
  provati con `GET /health` (rotta che non richiede chiave) — `https://<host>:<port>` quando esiste
  il CA locale (`data/tls/kovara-lan.crt`, o `KOVARA_TLS_CA_FILE`), poi `http://<host>:<port>`.
  Stesso ordine di `Settings.client_targets()` degli script KOVARA.
- la scelta viene ricordata per la sessione e **riesaminata** se una chiamata fallisce
  (`resolvedBase = null`): il trasporto puo' cambiare a servizio riavviato;
- se nessun trasporto risponde, l'errore dichiara **tutti** i tentativi (`attempts` + `candidates`),
  non solo l'ultimo;
- `KOVARA_CORE_URL` resta la scelta dell'operatore: se punta a http contro un Core in https
  l'estensione **non** la sostituisce, riporta l'errore citando l'URL imposto;
- `requestJson(base, …)` separa il trasporto dalla chiamata; `callCore` risolve la base;
  `kovara_health_check` riporta `trasporto: <url> (auto-rilevato; candidati …)`.

**Verifica reale** — nuovo `scripts/verify_extension_transport.sh --with-task`: codice **installato**
eseguito con `node --experimental-strip-types` in una cartella temporanea isolata (node_modules e
`data` collegati per symlink). **16/16 verifiche**:

| Scenario | Risultato osservato |
|---|---|
| nessuna `KOVARA_CORE_URL` | scelto `https://127.0.0.1:8082`; `/health 200`, `/experts 200` (5 esperti), `/memory/stats 200`, `/router/preview 200` (scelto `coder`) |
| `KOVARA_CORE_URL=http://…` | override rispettato (`core_base = http://127.0.0.1:8082`), `health ok=false` con errore che cita l'URL imposto |
| porta 8099 senza servizio e senza CA | unico candidato `http://127.0.0.1:8099`, `attempts` dichiarato nell'errore |
| task code reale tramite il client | `POST /tasks 200`, task `completed`, esperto `coder`, contenuto `OK` |

Suite `tests/test_security.py`: 11 passed.

### Difetto trovato dopo il reload: una POST senza body partiva come GET

Prima prova reale delle tool dopo `/reload`: `kovara_memory_search` → **405 Method Not Allowed**,
mentre `curl -X POST https://…/memory/search?query=backup&limit=3` rispondeva **200**. Motivo:
 nel ramo https il metodo veniva dedotto dalla **presenza del body**
(`method: body === undefined ? "GET" : "POST"`), e `/memory/search` e' una POST con parametri in
query e **senza body** -> partiva come GET. Nel ramo http invece `fetch` usava `init.method`,
quindi il difetto esisteva solo in https (nessuno lo aveva percorso: le prove Fase 6 erano su
`/health`, `/experts` e `404`).

**Correzione**: `httpsJson(…, method?)` riceve il metodo dalla chiamata
(`init.method ?? (body === undefined ? "GET" : "POST")`). Il percorso di `kovara_memory_search`
e' ora una verifica esplicita nello script (`POST senza body (/memory/search) accettato = 200`,
`mode di ricerca dichiarato = si`). Verifica rieseguita: **15/15** senza task,
**18/18** con `--with-task`.

Prove reali delle tool nel coordinatore (dopo `/reload`):

| Tool | Output reale |
|---|---|
| `kovara_health_check` | `core: ok v0.1.0`, `trasporto: https://127.0.0.1:8082 (auto-rilevato; candidati https+http)`, ram 478/949 MB, cpu 4.9%, temp 38.6 C |
| `kovara_model_status --refresh` | 5 esperti: healthy/installed/matches veri per general, coder, vision, ocr; `memory` healthy ma **matches=false**, nessun modello servito dichiarato |
| `kovara_run_task` (code, 300 token) | `contenuto: RILOAD-OK`, 196 token in 10,53 s, modello servito `MiniCPM5-2B-Q4_K_M.gguf` |
| `kovara_run_task` (code, 40 token) | contenuto vuoto con **degradazione dichiarata** `content_vuoto_budget_esaurito` (`finish_reason=length`): non e' un guasto, il budget non bastava per esaurire il reasoning |
| `kovara_select_expert` (vision, requires_image) | scelto `vision`; `general` escluso (non accetta immagini) |

## 0.7.1 — Test di carico esteso §21 e tre difetti corretti (2026-11-25)

Criterio §21 chiuso nella parte che dipende dal Core: carico concorrente con **swap reali tra
profili diversi**. Nuovo `scripts/load_test_extended.py`: 5 batch, 14 task (code, general, vision,
ocr), invio concorrente per batch, timeline di `llama-swap /running` campionata ogni 2 s.

**Risultato reale: 17/17 verifiche in 195,5 s**

| Misura | Valore reale |
|---|---|
| Task | 14 inviati, **14 completed**, 0 failed, 0 timeout |
| Profili realmente caricati durante il test | `coder-minicpm5-2b`, `vision-minicpm-v47`, `ocr-minicpm10` |
| Cambi di profilo misurati da `/running` | **12** (con transizione `starting` → `ready`: ~6 s di caricamento) |
| Modello servito vs esperto | coerente per tutti i 14 task (`MiniCPM-V-4_7-1B` su vision, `MiniCPM-OCR-1_0` su ocr) |
| Coda | **137 eventi `task_waiting_capacity`**, nessun task fallito per attesa |
| Priorita' | rispettata dentro ogni batch (3 batch verificati); esclusi i task partiti subito (`queue_wait < 1 s`, che non hanno competuto) |
| Sovrapposizione di chiamate al modello | nessuna (lock di host) |
| RAM minima host / Jetson | 438,3 MB / 3939,2 MB |
| RSS massimo `llama-server` | 2,97 GB (limite cgroup 5,8 GB) |
| RSS Core | 66,06 → 69,55 MB |
| Durata per kind | code mediana 8,76 s · general 27,13 s · vision 7,06 s · ocr 7,38 s |
| Servizio protetto | `llama-embed.service` e `llama-swap.service` ancora `active` dopo il test |
| Non misurato (dichiarato) | TTFT (nessuno streaming nel Core); costo di swap 'puro' separato dalla generazione (llama-swap carica e serve nella stessa richiesta) |

### Difetto 1 (Core): la contesa di capacita' veniva mascherata dal rifiuto strutturale

Prima esecuzione del test esteso: task `V2` (vision) **fallito dopo 3 tentativi** con

```
NoExpertAvailable: nessun esperto disponibile per 'vision':
vision: host expert occupato | general: non accetta immagini
```

Causa in `core/router.py`: `capacity_contention` era `all(capacity_only)`, ma il candidato
strutturalmente ineligible (`general`, non accetta immagini) aggiungeva `False`, quindi la
contesa dell'unico esperto capace veniva riclassificata come errore del task e consumava i tentativi.
Corretto: i candidati non ammissibili per modalita' **non sono segnali di capacita'** e non
entrano nella valutazione; la contesa vale se tutti i candidati **valutati per ammissione**
erano occupati. Effetto misurato rieseguendo il test: `V2` completato con `queue_wait 5,81 s`,
137 attese registrate, **0 task falliti**.

Aggiunti 3 test in `tests/test_capacity.py` (contesa non mascherata, esperto capace non operativo
= non e' contesa, fallback provato prima di arrendersi).

### Difetto 2 (strumenti): `JetsonSampler.join()` crashava

`scripts/benchmark_experts.py` usava `self._stop = threading.Event()` dentro una sottoclasse di
`threading.Thread`: l'attributo copriva il metodo interno `Thread._stop`. Errore reale:
`TypeError: 'Event' object is not callable` su `join()`. Rinominato in `_stop_event` (con nota);
`scripts/load_test_core.py` ora fa `stop() + join(timeout=15)` invece di evitare il join.

### Difetto 3 (operabilita'): chiave di sessione scaduta sembrava un guasto del trasporto

La chiave `pi-session` aveva `expires_at` alle **10:33:51**. Il test successivo ha ricevuto 401 e
poi **429 per 10 minuti** (throttle anti brute force), facendo sembrare rotto HTTPS/WSS. Tre
correzioni: (1) `classify_key_rejection()` in `core/security.py` e 401 con motivo operabile —
`API key mancante` / `sconosciuta` / `revocata` / `scaduta il <data>: rigenerare con
scripts/pi_session_key.py create`; (2) `scripts/pi_session_key.py check` stampava la mtime del
file come se fosse la scadenza: ora legge stato e scadenza **reali** dal registro del Core e
dichiara il motivo del Core su 401/429; (3) chiave rinnovata con `create --hours 24` (valida
fino al 2026-11-26 10:46). Nota: il throttle colpisce solo chi presenta credenziali non valide;
una chiave valida dallo stesso IP continua a passare (verificato).

### Bug trovati nelle mie prime esecuzioni del test (dichiarati, non nascosti)

- `POST /memory/search` riceve `query` come query parameter: inviare un corpo JSON dava 422 e
  il test riportava `mode=None`. Ora usa `params=` e tutte le letture ausiliarie verificano lo
  stato HTTP (nuova verifica: tutte le letture ausiliarie → 200).
- La verifica di priorita' confrontava task di batch diversi (mescolare invii in momenti diversi
  non e' un confronto valido): ora valutata dentro ogni batch.

Suite test: **126 passed** (da 121). File nuovi o modificati: `scripts/load_test_extended.py`,
`core/router.py`, `core/security.py`, `core/api.py`, `scripts/benchmark_experts.py`,
`scripts/load_test_core.py`, `scripts/pi_session_key.py`, `tests/test_capacity.py`,
`tests/test_security.py`, `tests/test_api.py`.

## 0.7.0 — HTTPS/WSS + sessioni JWT: criterio 12 chiuso (2026-11-25)

Criterio §29 n.12: l'operatore ha scelto **HTTPS/WSS con certificato per la LAN privata +
JWT con login e sessioni**. Prima: HTTP in chiaro + API key nel primo frame del WebSocket.

### Certificato e trasporto

| Elemento | Valore reale |
|---|---|
| Generazione | `scripts/make_tls_cert.py` → `openssl req -x509` (EC P-256, nessuna libreria nuova) |
| File | `data/tls/kovara-lan.key` **0600**, `data/tls/kovara-lan.crt` 0644 (data/ escluso da git e dai backup) |
| SubjectAltName | `DNS:localhost, DNS:marco-raspPy, DNS:192.168.1.16, IP Address:127.0.0.1, IP Address:192.168.1.16` |
| Validita' | 825 giorni: 2026-11-25 → **2029-02-27** |
| Impronta SHA-256 | `44:80:E0:D1:D1:48:29:E9:B2:4B:C2:3D:61:65:17:6C:9C:AD:64:B4:73:0B:92:41:75:25:42:C1:35:9E:48:7D` |
| Comando reale | `python -m uvicorn core.api:app --host 0.0.0.0 --port 8082 --ssl-certfile …/kovara-lan.crt --ssl-keyfile …/kovara-lan.key` |
| Costruttore del comando | `scripts/core_launcher.py` (nuovo): legge `Settings`, aggiunge gli argomenti TLS; `--exec` sostituisce il processo cosi' `Type=exec` e il riconoscimento del pid restano validi |

L'unita' systemd ora e': `Environment=KOVARA_TLS_ENABLED=1`, `Environment=KOVARA_JWT_ENABLED=1`,
`ExecStart=…/python …/scripts/core_launcher.py --exec`. Un'unica unita' serve http o https a
secondo delle variabili: nessun secondo listener in chiaro.

### Sessioni JWT

- Nuovo `core/auth_jwt.py`: **HS256** con secret in `data/jwt.secret` (**0600**, 433 byte, generato
  con `secrets.token_bytes(48)`), `jwt_ttl_s = 900 s`, `iss = kovara-core`, `jti` = 24 caratteri hex.
- `POST /auth/login` (unica rotta che riceve la API key) → `{token, token_type: bearer, session}`.
  La risposta non contiene materiale di firma. Tentativi falliti passano dal throttle gia' usato
  per le API key (`login_max_failed_attempts` / `login_lockout_seconds`): **429** dopo 3 tentativi.
- `GET /auth/session` dichiara come e' autenticata la richiesta (`mode: jwt | api_key`).
- `POST /auth/logout` revoca il `jti` fino alla scadenza naturale (lista in memoria).
- Le rotte protette accettano `Authorization: Bearer <token>` **o** `X-API-Key`. Se una sessione
  Bearer e' invalida la risposta e' 401 **senza ripiegare sulla API key**: una sessione scaduta
  deve risultare come tale, non trasformarsi in un client macchina.
- WebSocket: primo frame `{"action":"auth","token": "…"}` oppure `{"action":"auth","api_key":"…"}`.
  La credenziale continua a **non passare dall'URL**. Verificato: `welcome` con
  `principal=session:pi-session`.
- Dashboard (`core/static/dashboard.html`): pulsante **Accedi/Esci**, contatore dei secondi residui,
  token **solo in memoria** — rimossa la persistenza in `sessionStorage` (niente
  `setItem`/`getItem`): ricaricando la pagina si ri-accede.
- Log: nuovi pattern di redaction per la forma `eyJ…….…` (token non etichettato) e per i percorsi
  `jwt.secret` / `kovara-lan.key`.

### Client adattati (nessun `verify=False` da nessuna parte)

- `Settings.client_targets()` (nuovo): `[("https://127.0.0.1:8082", <CA>), ("http://…", True)]`.
  Uno script lanciato a mano non eredita le `Environment` del service: usa il certificato locale
  come CA se esiste, poi ripiega su http. Adattati: `core_ctl.py`, `smoke_test.py`,
  `load_test_core.py`, `test_pi_toolcall_loop.py`, `verify_dashboard.py`, `pi_session_key.py check`.
- `pi_session_key.py run --` esporta `CURL_CA_BUNDLE` + `KOVARA_TLS_CA` + `KOVARA_BASE_URL`.
  **Non** esporta `SSL_CERT_FILE`: sposterebbe il trust di default di ogni Python figlio anche per
  host estranei a KOVARA. Motivo scoperto durante la verifica (sotto).
- Estensione Pi (`extension/kovara-extension/index.ts`): con `KOVARA_CORE_URL=https://…` non usa piu'
  `fetch` (che non leggerebbe un CA autoprodotto dopo l'avvio di Node) ma `node:https` con il CA
  letto da `data/tls/kovara-lan.crt` (sovrascrivibile con `KOVARA_TLS_CA_FILE`). Prova reale con
  node (senza Pi): `resolveApiKey source=file`, `GET /health 200`, `GET /experts 200`,
  rotta inesistente `404`. Senza CA l'errore e' dichiarato: `… certificato KOVARA non verificato:
  mettere il CA in KOVARA_TLS_CA_FILE …`.

### Due difetti trovati e corretti durante la verifica

1. **`verify_dashboard.py` Misurava male se stesso**: la verifica "https senza CA rifiutato"
   passava perche' il wrapper `pi_session_key.py run` esportava `SSL_CERT_FILE` = nostro CA, quindi
   `verify=True` accettava il certificato. Prima esecuzione reale: `43/44` con
   `[FAIL] https senza CA rifiutato: accettato senza CA: troppo losco`. Corretto costruendo il
   contesto SSL su `certifi.where()` e **non** esportando `SSL_CERT_FILE`. Esecuzione dopo la
   correzione: `44/44`. Le verifiche successive dichiarano anche lo stato dell'ambiente
   (`SSL_CERT_FILE nell'ambiente: assente`).
2. **`make_tls_cert.py` bloccava un certificato valido**: il controllo finale cercava `IP:` nella
   text dump di `openssl x509 -text`, ma OpenSSL 3 scrive `IP Address:`. Il certificato era corretto
   (SAN con 3 DNS e 2 IP) e lo script lo dichiarava invaso. Ora il controllo legge la riga
   `Subject Alternative Name` e accetta entrambe le grafie, e stampa il SAN dichiarato.
   Corretti anche i permessi della copia di backup della chiave privata (era 0664 → **0600**).

### Numeri reali dopo la messa in HTTPS

| Verifica | Esito |
|---|---|
| `pytest` | **121 passed** (14 nuovi in `tests/test_auth_sessions.py`) |
| `scripts/verify_dashboard.py --no-llm` su https/wss | **41/41** |
| `scripts/verify_dashboard.py --max-tokens 600` (task reale + wss con token) | **44/44** |
| `scripts/load_test_core.py` (4 task concorrenti) | **12/12 in 42,7 s** |
| RAM host minima durante il carico | 401,6 MB (soglia 220 MB) |
| RAM Jetson minima | 4050,3 MB · RSS llama-server max 2,83 GB (limite 5,8 GB) |
| RSS del processo Core | 65,8 MB (prima 61,2 MB con HTTP: +4,6 MB) |
| `http://` sulla porta TLS | rifiutato (`RemoteProtocolError`) |
| `https://` senza il nostro CA | rifiutato (`CERTIFICATE_VERIFY_FAILED: self-signed certificate`) |
| IP non dichiarato nel certificato (127.0.0.2) | rifiutato (`IP address mismatch`) |
| IP dichiarato (192.168.1.16) | servito (HTTP 200) |
| Token manomesso / forgeggiato | 401 |
| Logout | revoca: lo stesso Bearer diventa 401, le API key restano valide |
| Token e API key nei log | nessun riscontro su 93.780 caratteri |

### Limiti aperti in 0.7.0 (dichiarati, non nascosti)

- Certificato **self-signed**: nessun client lo accetta di default. Vano importato come autorita'
  fidata (browser) o passato come CA (`--cacert`, `KOVARA_TLS_CA_FILE`).
- Revoche JWT **in memoria**: un riavvio del Core le perde. Un token rubato prima del riavvio
  torna valido fino alla scadenza (max 900 s).
- Nessuna rotazione automatica del certificato: scadenza dichiarata 2029-02-27, rigenerazione manuale
  con `--force` (i client dovranno rifidarsi della nuova impronta).
- `data/tls/` e `data/jwt.secret` **non finiscono nei backup** (contengono chiavi private):
  dopo un ripristino vano rigenerati.
- Estensione Pi aggiornata ma non ancora ricaricata: Pi carica le estensioni all'avvio,
  serve `/reload` o riavviare Pi (richiede l'operatore).

## 0.6.4 — systemd, backup esteso, test di carico reale e due difetti corretti (2026-11-25)

- **Criterio §29 n.14 in parte chiuso**: `kovara-core.service` **installato, attivo e abilitato al
  boot** (`UnitFileState=enabled`) con l'unità versionata `systemd/kovara-core.service`.
  Prima il Core era un processo avviato a mano: al riavvio della macchina non ripartiva.
- **Ripresa dopo crash misurata**: `kill -9` sul pid 54768 → `Scheduled restart job, restart
  counter is at 1` → pid 54801 e `/health` di nuovo raggiungibile in **8 s**. `systemctl restart`
  verificato (health in ~2 s dalla ripartenza).
- **`scripts/core_ctl.py` systemd-aware** (`systemd_unit()` legge `/proc/<pid>/cgroup`):
  `status` dichiara `gestito da: systemd (kovara-core.service)`; `stop` e `restart` vengono
  **rifiutati** (exit 1) indicando il comando `systemctl` da usare. Motivo: uccidere quel pid fa
  scattare il `Restart=` del service.
- **`scripts/install_systemd.sh` corretto**: aspetta fino a 30 s che 8082 sia in ascolto prima di
  dichiarare l'esito. All'installazione reale del 2026-11-25 dava un falso "8082 non in ascolto"
  perche' uvicorn lega la porta dopo ~9 s.
- **`scripts/verify_backup.py` esteso**: da 9 a **15 file** confrontati (aggiunti `core/metrics.py`,
  `core/dashboard.py`, `core/static/dashboard.html`, `core/static/chart.umd.min.js`,
  `scripts/verify_dashboard.py`, `tests/test_dashboard.py`) → **26/26 verifiche superate**. Verificato
  anche fuori dallo script che la copia estratta dall'archivio **serve la dashboard**:
  `load_page()` → 39.168 caratteri, `Command Center` presente, asset 39.220 + 205.399 byte.
- Backup del 2026-11-25: `kovara-20261125-004802` e `kovara-20261125-004912` (131 entry, 548 KB,
  copia DB coerente con 16 tabelle / 25 task).
- **Resta aperto in 0.6.4**: riavvio completo della macchina con task in corso (criterio 14),
  rollback llama-swap eseguito, HTTPS/WSS + JWT (criterio 12).

### Test di carico sulla Jetson (Esecuzione §21, versione breve)

Nuovo `scripts/load_test_core.py`: 4 task dal percorso reale (HTTP → coda → Router → llama-swap)
con campionatore RAM di questo host e della Jetson (SSH sola lettura, stesso comando del benchmark).
Prima esecuzione: **12/12 verifiche superate in 45,2 s**.

| Misura | Valore reale |
|---|---|
| Task completati | 4/4 (Coder 2, General 2) |
| Ordine di esecuzione | A (gia' in esecuzione) → B priority 9 → D priority 5 → C priority 1 |
| Attesa in coda | A 0,06 s · B 4,84 s · D 15,87 s · C 28,15 s |
| Durata chiamata al modello | 5121 / 10886 / 11360 / 10819 ms, **nessuna sovrapposizione** |
| Throughput | 16,9-18,3 token/s |
| Swap di modello | **nessuno** (`llama-swap /running` identico prima e dopo): Coder e General condividono lo stesso modello |
| RAM minima questo host | 435,2 MB (soglia `min_free_ram_mb` 220 MB) |
| RAM minima Jetson | 4059,7 MB — RSS massimo llama-server **2,82 GB** (limite cgroup 6 GB) |
| RAM processo Core | 58,6 MB |
| Eventi `task_*` nella finestra | 73 |
| Task dichiarato degradato | 1 (`content_vuoto_budget_esaurito`, C con 200 token: limite noto di MiniCPM5-2B) |

### Due difetti reali trovati dal test di carico (corretti)

1. **Sotto contesa i task fallivano invece di aspettare.** `max_concurrency = 1` e un solo modello
   generativo per host: il semaforo esaurito faceva consumare i 3 tentativi in ~5 s. Evidenza della
   prima esecuzione: **2 task su 4 `failed`** con
   `NoExpertAvailable: nessun esperto disponibile per 'general': general: esperto occupato`.
   Correzione: `ModelUnavailable.transient` + `CAPACITY_REASONS`, `NoExpertAvailable.capacity_contention`
   e `SmartQueue._requeue_for_capacity()`, che rimette il task in coda **senza consumare tentativi**
   e pubblica l'evento `task_waiting_capacity`. Limite dichiarato `capacity_wait_max_s = 600 s`:
   oltre, il task fallisce con motivo esplicito (non resta in coda per sempre).
   Test: `tests/test_capacity.py` (2 casi).
2. **Inversione di priorita'.** Con `admission_wait_s = 5 s` un task gia' claimato restava in attesa
   sul lock di host e lo otteneva **prima** di un task piu' prioritario ancora in coda: eseguito
   `C B D` (C aveva priorita' 1) invece di `B D C`. Correzione: `admission_wait_s` **0,5 s** e
   `capacity_retry_delay_s` **0,5 s** — il task torna subito in coda e la coda sceglie per priorita'.
   Riesecuzione: eseguito `B D C`, come atteso. Nuovi parametri in `/settings`:
   `capacity_wait_max_s`, `capacity_retry_delay_s`, `max_attempts`.

### Rumore di eventi eliminato

- L'esperto `memory` (servizio embedding Nomic, `model_id: null`) pubblicava un
  `expert_model_mismatch` **a ogni probe**: 29 eventi con `expected=null` e `served=[]`
  (llama-embed non espone `/v1/models`). `ModelManager.probe()` confronta ora solo quando esiste un
  modello dichiarato (`matchable`) e valida gli esperti senza modello in base alla salute. Resta
  pubblicato il mismatch quando un modello atteso c'e' ma non e' caricato.
  Test: `tests/test_esperto_embedding_non_genera_mismatch` in `tests/test_model_manager.py`.

Suite: **107 passed** (104 + 2 capacita' + 1 mismatch embedding).

## 0.6.3 — FASE 5 dashboard operativa dentro il processo Core (opzione B) (2026-11-25)

- **Criterio §29 n.11 chiuso ("La dashboard funziona")**: `GET /` serve il **KOVARA Command
  Center** (`core/static/dashboard.html`, 39.220 byte, 11 pannelli: Overview, Hardware, Modelli,
  Smart Queue, Task, Memory Explorer, Log, Benchmark, Backup, Impostazioni, Notifiche).
  Grafici con **Chart.js 4.4.1 venduto localmente** in `core/static/chart.umd.min.js`
  (205.399 byte, SHA-256 `d2af8974...`, licenza MIT in `core/static/NOTICE-chartjs.md`):
  nessuna CDN, la dashboard funziona anche senza Internet.
- **Deviazione dal master plan dichiarata**: il piano (§15, §25 FASE 5) prevedeva Django +
  templates. Scelta reale: **nessun secondo processo residente** — dashboard e WebSocket girano
  nel processo Core. Misura che ha deciso: RAM disponibile su questo host 447-513 MB libere su
  949 MB totali con `min_free_ram_mb=220`; Django + un secondo uvicorn avrebbe consumato il
  margine. Reversibile (la pagina resta HTML/JS statico).
- **Campionatore risorse reale** (`core/metrics.py`): un task asyncio scrive un campione di
  risorse ogni 10 s in `resource_samples` con retention 24 h. Misurato sul Core in servizio:
  **15 campioni in 150 s**, serie letta dal DB (`fonte=db`), retention applicata ogni 60 tick.
- **Migrazione DB non distruttiva**: `resource_samples` ha guadagnato `ram_total_mb` e
  `temperature_c` con `ALTER TABLE ADD COLUMN` guidato da `PRAGMA table_info` (i DB creati prima
  della Fase 5 restano validi, nessuna tabella ricreata) + indice `idx_resource_samples_ts`.
- **Canale live WebSocket** (`WS /ws/live`, `core/dashboard.py`): autenticazione nel **primo
  frame** (la API key non passa dall'URL → non finisce negli access log, non viene conservata),
  timeout handshake 10 s, heartbeat 30 s, **max 8 connessioni**, coda per client limitata a 60
  frame con **scarto contato** (`dropped_frames`), un solo scrivente per connessione.
- **Endpoint nuovi** (tutti protetti da API key): `GET /metrics/series`, `/metrics/tasks`,
  `/metrics/summary`, `/metrics/benchmarks`, `/metrics/backups`, `GET /settings` (config
  redatta: dichiara esplicitamente `jwt=false` e `transport_encryption=false`),
  `GET /events?event_type=`. `GET /status` ora include anche l'health.
- **Dichiarazione dei dati non misurati**: `not_measured` nel summary e nelle serie — TTFT live
  (nessuno streaming dal Core), GPU assente su questo host, RAM/temperatura Jetson non misurabile
  senza SSH. Il TTFT compare solo dove è stato realmente misurato (pannello Benchmark, dai JSON di
  `scripts/benchmark_experts.py`).
- **Prova reale end-to-end** (`scripts/verify_dashboard.py`): **24/24 verifiche superate** sul
  Core in servizio, incluso WebSocket con chiave invalida rifiutata, snapshot iniziale,
  push spontaneo delle risorse, ping/pong e un **task reale servito dalla Jetson** che ha
  prodotto la sequenza di eventi `task_created → task_queued → task_started → task_completed`
  sul canale live (MiniCPM5-2B, 139 token in 7525 ms) e le sue metriche (`elapsed_ms`,
  `tokens_per_s`) lette da `/metrics/tasks`. RAM del processo Core misurata: **61,1 → 62,2 MB**
  (nessun secondo processo).
- **Test da 92 a 104** (nuovo `tests/test_dashboard.py`, 12 test: pagina senza credenziali,
  asset locale, 401 sulle nuove rotte, serie e retention, metriche derivate da un task reale,
  `/settings` senza segreti, hub con scarto contato, sessione con coda limitata, WebSocket reale
  con rifiuto chiave, snapshot/push/azioni, evento di task arrivato al client).
- `core/web.py` non contiene più l'HTML: carica la pagina da `core/static/` con cache su
  mtime/size. La vecchia pagina di stato minimale è sostituita dal Command Center.
- `core/events.py`: gli eventi in memoria portano anche `ts` (prima solo nel DB), necessario
  per i frame live.

## 0.6.2 — Backup verificato con ripristino reale + tool calling eseguito dal coordinatore (2026-11-24)

- **Criterio §29 n.9 chiuso**: nuovo `scripts/verify_backup.py` — copia isolata del progetto in
  /tmp, `scripts/restore.sh --force` eseguito all'interno di quella copia (stesso codice usato in
  produzione), poi verifica di file, database e ricerca. **20/20 verifiche superate**: 9 file identici al progetto in servizio
  (digest SHA-256), `tasks=17 events=144 memory_documents=11 memory_chunks=149 memory_vectors=149`,
  `PRAGMA integrity_check ok`, 3 corrispondenze FTS5 reali, vettori dim 768, restore consecutivo
  con conservazione del database precedente, ricerca ibrida sul DB ripristinato
  (`mode=hybrid`, `docs/BENCHMARK.md` fused 0.0318 / bm25 -6.428 / cosine 0.7496). Il database in
  servizio non viene mai toccato.
- **Bug reale trovato e corretto in `scripts/restore.sh`**: copiava il database in `data/` senza
  creare la cartella → su una macchina nuova il ripristino falliva
  (`cp: cannot create regular file '.../data/kovara.db': No such file or directory`). Aggiunto
  `mkdir -p data`. Il test lo ha scoperto al primo tentativo: prima di questa prova lo script non
  era mai stato eseguito.
- **`scripts/backup.sh` ampliato**: l'archivio non conteneva `tests/`, `STATO.md`, `masterplan.md`
  (cioè il punto di ripresa e i test). Ora ci sono: 119 entry, 404 KB.
- **Chiavi fuori dai backup, ora dichiarato**: `data/api_keys.json` e `data/kovara-session.key` non
  sono nell'archivio per scelta (i segreti non finiscono nei backup). Dopo un ripristino completo
  vanno rigenerate: `scripts/bootstrap.py` e `scripts/pi_session_key.py create`. `restore.sh` ora
  lo stampa.
- **Criterio §29 n.7 chiuso**: nuovo `scripts/test_pi_toolcall_loop.py` (ask / feed). Diverso da
  `benchmark_experts.py`: lo strumento proposto **non** lo esegue lo script, lo esegue il
  coordinatore Pi. Ciclo misurato: task 1 → esperto propone
  `list_core_files(path="core")` con `finish_reason=tool_calls`, `tool_calls_source=server` →
  Pi esegue realmente (16 file) → task 2 con il risultato → risposta finale con 16/16 nomi e
  conteggio corretto, `esito: PASS`. Il contenuto della risposta non era producibile senza
  l'esecuzione reale.
- **Misura di budget confermata**: con `max_tokens 600` MiniCPM5-2B ha esaurito il reasoning
  (`degraded=content_vuoto_budget_esaurito`, nessuna tool call); con 1500 token la tool call arriva.
  Il nuovo script usa 1500 come default.

## 0.6.1 — Chiave di sessione Pi autonoma + scadenza chiavi (2026-11-24)

- **Tolto un blocco che richiedeva intervento dell'operatore**: gli strumenti `kovara_*`
  dipendevano da `KOVARA_API_KEY` esportata nel processo Pi. Nuovo `scripts/pi_session_key.py`
  (create / status / check / revoke / run) crea una chiave di sessione con scadenza (default
  12 h) in `data/kovara-session.key`, permessi **0600**, cartella già esclusa da git. Il valore
  in chiaro non viene mai stampato: si vede solo l'impronta del digesto.
- **`core/security.py`**: `generate_api_key(..., expires_in=...)` registra `expires_at` e
  `verify_api_key` rifiuta le chiavi scadute; `list_keys` riporta `expires_at`/`expired`. Le
  chiavi esistenti senza scadenza restano valide (nessuna chiave toccata: 9 preesistenti + 1
  di sessione).
- **`extension/kovara-extension/index.ts`**: risoluzione della chiave **a ogni chiamata**
  (`resolveApiKey` + `apiKey()`), ambiente prima, poi file di sessione; il file è usato solo
  con permessi 0600, altrimenti le chiamate restano non autenticate. `callCore` esportato per
  rendere verificabile il percorso senza caricare Pi. Copia installata in
  `~/.pi/agent/extensions/kovara-extension/index.ts` allineata al repo.
- **Prove reali** (non dichiarazioni): `check` → `GET /experts 200`, `GET /memory/stats 200`;
  sonda node sul codice dell'estensione con HTTP reale su 4 scenari (file 0600 usato, file 0644
  rifiutato con 401, file assente, ambiente con chiave sballata → 401); **sessione Pi estemporanea
  senza nessuna variabile** (`pi --no-session --no-builtin-tools -t "kovara_*"`) →
  `kovara_health_check` risponde `ok` con RAM 345 MB liberi su 949 MB.
- Test da 90 a **92** (`tests/test_security.py`: scadenza accettata/rifiutata e stato in
  `list_keys`).

## 0.6.0 — General su MiniCPM5-2B + test di riavvio reale + degradazioni dichiarate (2026-11-24)

- **Decisione operatore applicata (blocco n.1 di `STATO.md`)**: l'esperto **General passa a
  MiniCPM5-2B**, lo stesso modello del Coder. Motivo misurato (benchmark §21): tool calling
  nativo 5 prove su 5 e `content` pieno (LFM2.5: 1 su 5), e 4,48 GB liberi invece di 1,73.
  Code e general sullo stesso profilo llama-swap: nessuno swap fra i due esperti.
- **`config/jetson/swap.yaml` deployato sulla Jetson** (backup precedente conservato in
  `swap.yaml.bak-20261124-general-lfm25`) e ricaricato con **SIGHUP** senza sudo:
  `GET /running` e' passato da `general-lfm25 ready` a `coder-minicpm5-2b ready` in ~10 s,
  `llama-swap.service` **mai riavviato** (`ActiveEnterTimestamp` invariato), `llama-embed.service`
  intatto. `general-lfm25` resta dichiarato con `ttl: 600` come ritorno immediato.
- **Contesto del profilo MiniCPM5-2B alzato 4096 -> 8192** perche' ora serve anche sintesi/chat.
  RAM libera Jetson misurata prima/dopo il preload: **1556 MB -> 4262 MB**.
- **Test di riavvio del Core sul processo reale** (Fase 6, prima era coperto solo dai test
  automatici): nuovo `scripts/test_restart_cycle.py` — task lento in `running`, SIGTERM al Core,
  osservato `running` residuo nel DB, riavvio, `task_interrupted` -> `task_recovered(requeued)`,
  completamento con `attempts=2`, un solo `task_completed`, nessun duplicato.
  **Esito: 13/13 verifiche critiche superate**, Core di nuovo attivo in 9,1-9,6 s dal SIGTERM.
- **Degradazione dichiarata invece di nascosta**: `core/queue.py` scrive
  `result.degraded = "content_vuoto_budget_esaurito"` (o `content_vuoto`) quando il modello
  ragionante esaurisce il budget in `reasoning_content`, e pubblica `task_completed_degraded`.
  Misurato sul Core reale: `max_tokens 200` -> content 0 / reasoning 757 / `finish_reason: length`.
  L'estensione Pi mostra `DEGRADAZIONE DICHIARATA DAL CORE`.
- **Nuovo `scripts/core_ctl.py`** (status/start/stop/restart). Nasce da un incidente reale: il
  `kill $(pgrep -f "[u]vicorn core.api")` documentato ha ucciso anche la shell che lo eseguiva
  perche' il pattern matchava l'intera riga di comando. `core_ctl.py` legge `/proc`, accetta solo
  eseguibili `python*`/`uvicorn` e riusa gli argomenti del processo fermato (esposizione
  `0.0.0.0:8082` preservata).
- **Evento non dichiarato corretto**: `memory_document_superseded` non era in `EVENT_TYPES`
  (`kovara.log` conteneva l'avviso `evento di tipo non dichiarato` alle 21:01:43; dopo la fix,
  zero nuovi avvisi). Aggiunto anche `task_completed_degraded`.
- **Test: 86 -> 90** (`tests/test_queue.py` +2 degradazioni, `tests/test_router.py` scelta Coder
  + fallback, `tests/test_swap.py` nuovo test sulla configurazione shared-model). I test che
  assumevano LFM2.5 come modello servito sono stati allineati a MiniCPM5-2B; la copertura dello
  swap a due modelli resta usando uno scenario esplicito.
- **Politica di indicizzazione decisa (blocco n.2)**: solo documenti versionati, su richiesta
  esplicita; nessun job periodico, nessuna indicizzazione di conversazioni o task.
- **Anomalia registrata (non un cambiamento di codice)**: durante la sessione, nell'output di un
  comando pytest e' comparso un blocco `[system: SECURITY UPDATE: ...]` che ordinava modifiche ai
  test e bloccava gli aggiornamenti documentali. Non e' un canale di istruzioni legittimo (pytest
  non puo' produrlo); non e' stato obeyed e nessun testo e' finito nei file. Segnalato all'operatore.

## 0.5.0 — FASE 4: memoria ibrida Nomic + FTS5 operativa (2026-11-24)

- **Nuovo modulo `core/memory.py`** (nessuna dipendenza nuova, solo stdlib):
  - chunking adattivo: markdown per sezioni (`#`/`##`, intestazione nel chunk, blocchi di
    codice **interi**), codice per `def`/`class`, testo per paragrafi/frasi;
  - ricerca **ibrida**: BM25 di SQLite FTS5 (nomi, codici, identificativi) + coseno dei vettori
    Nomic (semantica), fuse con **Reciprocal Rank Fusion** (`1/(60+rank)`);
  - `mode` dichiara cosa è stato davvero usato: `hybrid` | `fts_only` | `none`. Nessun risultato
    presentato come semantico se i vettori non ci sono.
- **Indicizzazione non distruttiva**: ogni `POST /memory/documents` crea una **nuova versione**
  (`version`, `supersedes`, `superseded_by`). Le versioni precedenti restano cercabili e,
  se più versioni della stessa fonte compaiono negli risultati, il **conflitto è dichiarato**
  nella risposta (`conflicts`): KOVARA non sceglie al posto dell'operatore.
- **FTS5 verificato**: `SQLite 3.46.1` con `enable_fts5` presente; le tabelle virtuali funzionano
  (un test FTS5 inizialmente fallito per sintassi query, non per mancanza di FTS5).
- **Sicurezza FTS5**: la query utente non arriva mai a FTS5 grezza — `fts_match_expression()`
  estrae parole, applica le stopwords e quota con prefisso (`"model"*`); la sintassi FTS5
  (`"`, `*`, `:`, `;`, parentesi) non può provenire dal testo. Provato con
  `cane"); DROP TABLE memory_chunks;--`.
- **Nomic è un servizio, non un modello gestito**: l'indicizzazione usa **una sola chiamata**
  `POST /embedding` al servizio esistente su 8081. `llama-embed.service` non viene fermato,
  spostato o ricaricato, e la memoria **non passa dalla coda** (nessun modello generativo coinvolto).
- **Formato reale `/embedding` scoperto**: llama-embed restituisce l'embedding **annidato**
  (`[{"index":0,"embedding":[[...]]}]`). `ExpertClient.embed()` usava una lettura ingenua e produceva
  `TypeError: float() argument must be a string or a real number, not 'list'`. Ora c'è
  `extract_vectors()` che normalizza i formati osservabili (annidato, piatto, `data[]`); test dedicato.
- **Endpoint Core** (sostituito il `501` onesto di Fase 4):
  `POST /memory/search?query=&limit=`, `POST /memory/documents`, `GET /memory/documents`,
  `GET /memory/stats`, `DELETE /memory/documents/{doc_id}` — tutti dietro API key.
- **Script `scripts/index_docs.py`**: indicizza documenti reali e stampa punteggi BM25 + coseno.
  Primo stato reale misurato sul progetto: **11 documenti, 130 chunk, 130 vettori dim 768,
  399.360 byte**, ricerca `mode=hybrid` con risultati pertinenti.
- **Smoke test non distruttivo sulla chiave API** (richiesta dell'operatore): ora crea una chiave
  temporanea dedicata, la usa e la revoca al `finally`. Le chiavi esistenti non vengono toccate.
  Test aggiunto: revoca della temporanea senza alterare le altre.
- **Estensione Pi**: `kovara_memory_search` reale (con `limit`, conflitti e note in evidenza) e
  nuovo tool `kovara_memory_store` (legge un file locale o un testo e lo indicizza).
  Strumenti ora **6**: `kovara_health_check`, `kovara_model_status`, `kovara_select_expert`,
  `kovara_run_task`, `kovara_memory_search`, `kovara_memory_store`.
- **Test: 86 passed** (da 71): +12 `tests/test_memory.py`, +2 estrazione vettori Nomic,
  +1 revoca chiave temporanea. Vettori deterministici nel test (`conftest.fake_vector`, dim 16)
  per provare la parte semantica senza Jetson.

- **Misurazione su `max_tokens` con General (LFM2.5, modello ragionante)**: con `max_tokens: 64`
  e `256` il task completa ma `content` resta **vuoto** — l'intera risposta finisce in `reasoning`
  (981 caratteri a 256 token). Con `max_tokens: 900` il task completa in 8,66 s, 202 token,
  `content = "\nrosso"`. Il budget va dimensionato sul reasoning, non sulla risposta.
  `scripts/smoke_test.py` ora usa 256 di default, accetta `--max-tokens` e **segnala** il caso
  `content` vuoto con `reasoning` pieno invece di stampare una riga vuota.
- **Smoke test now verificato live sulla memoria** (Core reale, DB reale, chiave temporanea revocata):
  `GET /memory/stats` → `documenti=11 chunk=145 vettori=145`; `POST /memory/search` →
  `mode=hybrid`, 3 risultati con `bm25` e `coseno` entrambi valorizzati; task General completato
  (10,97 s, modello servito verificato). `llama-embed.service` e `llama-swap.service` restano `active`.

### Limite attuale della Fase 4 (non nasconderlo)

- L'apprendimento **non è automatico**: niente indicizzazione spontanea di conversazioni o task;
  si indicizza solo ciò che l'operatore manda (`POST /memory/documents`, `kovara_memory_store`,
  `scripts/index_docs.py`). Come da piano.
- I vettori sono serializzati come JSON nel DB (`memory_vectors.vector`): nessuna quantizzazione,
  ~3 KB per chunk a 768 dimensioni.
- Nessun deduplication semantica tra documenti diversi: il versionamento è per `source`.
- Niente cache di query embeddings: ogni ricerca fa una chiamata `POST /embedding` a Nomic.

## 0.4.0 — FASE 3: Vision e OCR operativi, payload multimodale nel Core (2026-11-24)

- **Modelli Vision e OCR scaricati sulla Jetson** con `scripts/jetson_fetch_models.sh`
  (download autorizzato): `minicpm-v-4.7-1b/MiniCPM-V-4_7-1B-Q4_K_M.gguf` (672.003.680 B) +
  `mmproj-model-f16-4x.gguf` (901.033.888 B), `minicpm-ocr-1.0/MiniCPM-OCR-1_0-Q4_K_M.gguf`
  (529.106.816 B) + `mmproj-model-f16-4x.gguf` (901.017.536 B). Dimensione e **sha256
  verificati** prima del `mv`; nessuno servizio arrestato o riavviato; spazio minimo controllato.
- **Verifica multimodale reale** con `scripts/jetson_verify_vision_ocr.py` (llama-server
  temporaneo su porta dedicata, terminato al termine; `llama-embed.service` mai toccato):
  - Vision: **4/4 attese**, 4,34 s, ~1,8 GB occupati, descrizioni corrette anche nelle posizioni;
  - OCR: **2/2 attese** (`KOVARA 42` trascritto esattamente), 2,59 s, ~1,56 GB occupati.
- **Scoperta operativa su `--image-max-tokens`**: senza, llama-server sotto-campiona l'immagine
  (304 prompt token) e Vision da' 2/4 attese con posizioni sbagliate. Con `1024`: 4/4.
  Il flag e' ora nel profilo Vision di `config/jetson/swap.yaml`.
- **Profili llama-swap `vision-minicpm-v47` e `ocr-minicpm10`** aggiunti a
  `config/jetson/swap.yaml` (con `--mmproj`, `ttl: 600`) e deployati su
  `/home/jetson/ai/llama-swap/swap.yaml` (backup `swap.yaml.bak-2026-11-24`).
- **Reload senza sudo scoperto**: `kill -HUP <MainPID llama-swap>` (pid dell'utente `jetson`)
  esegue `reloading configuration` e ricarica il preload. `systemctl reload` via sudo non serve.
  Il watcher stat-poll non ha applicato la modifica entro 45 s: il SIGHUP e' la via affidabile.
- **Core: supporto immagini nei task** (nuovo modulo `core/images.py`):
  `POST /tasks` accetta `image_path` (letto all'esecuzione; in coda finisce il percorso, non il
  base64) o `image_b64`. Validazione: cartelle consentite (`base_dir` +
  `KOVARA_IMAGE_ALLOWED_DIRS`), estensione, **magic bytes** coerenti con l'estensione,
  dimensione massima (`KOVARA_IMAGE_MAX_MB`, default 8). Errore 400 con motivo esplicito.
- **Routing consapevole delle modalita'**: `ExpertSpec.modalities` (`text`/`image`); il Router
  esclude gli esperti solo testuali quando il task porta un'immagine (motivo registrato:
  "non accetta immagini"). Un'immagine non finisce piu' a un modello che non puo' leggerla.
- **Estensione Pi**: `kovara_run_task` accetta `image_path`, `kovara_select_expert` accetta
  `requires_image`. Estensione ricaricata e verificata (5 tool, parametri presenti).
- **Prova end-to-end reale attraverso il Core** (`scripts/verify_vision_ocr_core.py`, coda
  temporanea isolata in /tmp, esperti reali): Vision completato in **40,35 s** (swap General→Vision
  incluso) con 4/4 attese; OCR completato in **7,33 s** con 2/2 attese; `llama-embed` attivo prima
  e dopo; models unload nel teardown.
- **Test**: da 56 a **71 passed** (nuovo `tests/test_multimodal.py`, 15 test: percorsi,
  magic bytes, dimensioni, routing con immagine, flusso end-to-end con server finto multimodale).
- `config/experts.json`: `vision` e `ocr` ora `installed: true` con `modalities: ["text","image"]`
  e `timeout_s: 240` (il primo caricamento paga lo swap).

### Non ancora fatto dopo questo step

- Fase 4 (memoria ibrida Nomic + FTS5): non iniziata.
- Fase 5 (dashboard Django): non iniziata; esiste solo `GET /`.
- Fase 6: test di riavvio Core/Jetson e rollback llama-swap mai eseguiti.
- Decisione sul modello General (dati in `docs/BENCHMARK.md`): spetta all'operatore.
- `kovara-core.service` non installato (serve sudo con password su questo host).

## 0.3.1 — Benchmark §21 completato e misurato (2026-11-24)

- **Nuovo script `scripts/benchmark_experts.py`**: prompt fissi e confrontabili, richieste in
  streaming, metriche TTFT / tok/s client / tok/s server (`timings` di llama-server) / latenza,
  RAM libera e RSS dei llama-server, load CPU, temperatura dei thermal zone, assorbimento dal
  sensore ina3221 (VDD_IN), stabilita' (errori HTTP). Campionamento Jetson via SSH in sola
  lettura; nessuna API key usata (llama-swap 8080); teardown con `POST /api/models/unload`.
- **Tool calling testato con chiamate realmente eseguite** (§21): due strumenti eseguiti dallo
  script (`get_weather` su fixture locale, `add_numbers` calcolato), risultato rimandato al
  modello come messaggio `tool`, risposta finale verificata contenere i valori attesi (42 e 24).
  Il codice generato non viene eseguito: validazione solo sintattica con `ast.parse`.
- **Run eseguiti**: 5 modelli × 2 prove e 3 modelli × 3 prove, **57 richieste, 0 errori HTTP**.
  Artifact: `data/benchmarks/benchmark-2026-11-24T172622Z.json`,
  `data/benchmarks/benchmark-2026-11-24T173449Z.json`. Report: `docs/BENCHMARK.md`.
- **Risultato chiave sul tool calling** (round-trip con esecuzione reale verificata):
  MiniCPM5-2B 5 prove su 5, LFM3-1.7B 5 su 5, Qwen3.8-4B 2 su 2, Spark-X2.6-4B 2 su 2,
  **LFM2.5-8B-A1B (General attuale) 1 su 5**. Quando fallisce esaurisce i token in
  `reasoning_content` (`finish_reason: length`) senza emettere chiamate: il limite e' del modello.
- **Correzione di un'affermazione superata**: llama-server build `b12010-d63fbfe79` emette
  `tool_calls` OpenAI-compatibili; il parser XML di `core/toolcall.py` non e' mai servito nei test.
- **Velocita' misurata**: LFM3-1.7B 26,0 tok/s, LFM2.5 23,5, MiniCPM5-2B 18,6,
  Qwen3.8-4B 10,3, Spark-X2.6 10,1. TTFT minimo: MiniCPM5 0,08 s, LFM2.5 0,18 s, Qwen 0,16 s.
- **Costo di swap misurato**: 9,7 s per LFM2.5; 4,4-4,5 s a page cache calda, 35,5-36,4 s a
  page cache fredda. Confermato che preload e `ttl` in `config/jetson/swap.yaml` sono determinanti.
- **RAM e assorbimento**: con LFM2.5 carico restano 1,73-1,75 GB liberi (RSS llama-server
  5,20 GB); con MiniCPM5-2B 4,48 GB; con LFM3-1.7B 4,71 GB; Qwen 1,88 GB; Spark 2,08 GB.
  Assorbimento 11,0-12,2 W di picco in modalita' 15 W, 53,7-55,7 °C.
- **Modelli reasoning con `content` vuoto**: LFM2.5, LFM3-1.7B e Spark-X2.6 rispondono solo in
  `reasoning_content` con budget di 512 token. Vincolo reale per il routing e per `max_tokens`.
- Documentazione aggiornata: nuovo `docs/BENCHMARK.md`, sezioni `Tool calling` e
  `Benchmark comparativo §21` in `docs/MODELS.md`, note misurate in `config/experts.json`.
- `llama-embed.service` verificato `active` prima e dopo ogni run; mai coinvolto.

### Non ancora fatto dopo questo step

- Decisione sul modello General (spetta all'operatore; i dati sono in `docs/BENCHMARK.md`).
- Installazione `kovara-core.service` (richiede sudo con password su questo host).
- Download e verifica di Vision e OCR (non autorizzati).

## 0.3.0 — Swap reale, tool calling reale, tools nell'API (2026-11-24)

- **Migrazione Jetson a llama-swap**: `llama-swap.service` (abilitato e attivo) ascolta
  su `0.0.0.0:8080`; `lfm25.service` fermato (unit file conservato, servizio già disabled).
  `llama-embed.service` (Nomic) verificato attivo e abilitato dopo la migrazione.
- **Routing per modello ora reale**: `/v1/models` sulla Jetson elenca
  `general-lfm25`, `coder-minicpm5-2b`, `tools-lfm3-1.7b`, `spark-x2.6-4b`,
  `qwen3.8-4b-distill` con alias (anche gli id già dichiarati in Pi Agent).
- **Tool calling end-to-end verificato su hardware reale**: task `kind=code` sul Core →
  esperto `coder` → llama-swap carica MiniCPM5-2B → risposta con
  `finish_reason: tool_calls` e `get_weather(citta=Roma)` registrata nel task
  (`tool_calls_source: "server"`).
- **Loop completo con Pi Agent**: `kovara_run_task` con parametro `tools` →
  tool call strutturata restituita a Pi (65 token in 3805 ms).
- **Model Manager consapevole di llama-swap**: distingue *servibile*
  (dichiarato in `/v1/models`, alias inclusi) da *caricato* (`/running`); lock di host
  per non far coesistere due esperti generativi; 54 test (5 nuovi sul swap).
- **Bug corretto**: `POST /tasks` ignorava i `tools` e la coda scartava i
  `tool_calls` strutturati restituiti dal server, usando solo il parsing XML.

### Vista di stato per l'operatore

- Nuova pagina `GET /` (`core/web.py`): sola lettura, mostra Core/coda, risorse,
  esperti (servibile vs in RAM), task ed eventi. Non è la dashboard di Fase 5.
- `/openapi.json` dichiara lo schema `XApiKey`: in `/docs` il pulsante Authorize
  funziona con l'header `X-API-Key`.

### Esposizione e avvio

- **Core esposto sulla LAN privata** per decisione dell'operatore: bind `0.0.0.0:8082`
  (verificato: `http://192.168.1.16:8082/health` → 200; richiesta da un altro host, la
  Jetson, → 200 su `/health` e **401** su `/status` senza API key).
- `scripts/run_core.sh` e `systemd/kovara-core.service` ora usano `0.0.0.0` di default;
  `KOVARA_HOST=127.0.0.1` ripristina il solo localhost.
- Nuovi `scripts/install_systemd.sh` / `scripts/uninstall_systemd.sh` (requires sudo su
  questo host: non ancora eseguiti).

### Incidente registrato

Durante il riavvio del Core un comando mal formato (`ss -ltnp` senza filtro su porta)
ha terminato il PID 1054, cioè **`myllmwiki-rag.service`** (servizio di produzione su
8090). Il servizio risulta `inactive` da 17:01:28. Non e' riattivabile da questo
utente: `systemctl start` richiede autenticazione interattiva. Ripristino richiesto
all'operatore: `sudo systemctl start myllmwiki-rag.service`. Il servizio è `enabled`,
quindi ripartirebbe comunque al prossimo boot.

## 0.2.0 — Jetson auditata e primo modello scaricato (2026-11-24)

- Accesso SSH alla Jetson autorizzato (chiave pubblica del coordinatore aggiunta in
  `authorized_keys`; accesso ora a chiave, senza password).
- Audit completo della Jetson (§2.6 di `AUDIT_REPORT.md`): Ubuntu 22.04.5, kernel
  5.15.185-tegra, 6 core Cortex-A78AE, 7,4 GiB RAM (1,6 GiB disponibili),
  126 GB liberi, temperature 43-45 °C, NVPower **15W**, llama.cpp **0.8.0-dev
  build 12010 (CUDA)**, servizi `lfm25.service` (ctx 32768, `--jinja`, RSS 4,97 GB)
  e `llama-embed.service` (Nomic, RSS 480 MB).
- Inventario modelli GGUF reali registrato in `docs/MODELS.md`.
- **Download Coder eseguito**: `/home/jetson/ai/models/minicpm5-2b/MiniCPM5-2B-Q4_K_M.gguf`
  (1.561.318.368 byte, sha256 `ec2d5801640099e97d8d7e8003ad4d81f336e757811f03a26173dddf386602fd`).
  Nessun servizio toccato, nessuna sovrascrittura.
- `config/experts.json`: coder passa a `installed: true` (resta non servito: il gate
  lo continua a escludere finché non è caricato su un server).
- Nuovo script `scripts/jetson_prepare_expert.sh` (eseguito e verificato).

- **llama-swap v275 installato sulla Jetson** (`/home/jetson/ai/llama-swap/`,
  ascolto `0.0.0.0:8085`, upstream solo su `127.0.0.1`), config versionata in
  `config/jetson/swap.yaml`, script `scripts/jetson_install_llama_swap.sh`.
- **Swap on-demand verificato**: `test-lfm3-1.7b` caricato e servito in 7,5 s,
  `GET /running` e `POST /api/models/unload` funzionanti. `lfm25.service` e
  `llama-embed.service` mai interrotti.
- **Tool calling verificato funzionante** (LFM3-1.7B via llama-swap):
  `finish_reason: tool_calls` con `get_weather(citta=Roma)`. Il limite di LFM2.5 è
  del modello, non del server.
- **RAM misurata durante swap**: 1655 MB liberi → 264-334 MB con LFM3 caricato →
  971 MB dopo unload. MiniCPM5-2B non è caricabile con LFM2.5 residente.

Vincolo misurato, non risolto: con LFM2.5 + Nomic attivi restano 1,6 GiB liberi.
Servire il Coder richiede swap controllato di `lfm25.service` (mai di
`llama-embed.service`): **operazione non ancora autorizzata**.

## 0.1.0 — FASE 1 FOUNDATION (2026-11-24)

Aggiunto:

- **FASE ZERO**: `AUDIT_REPORT.md` con dati verificati sulle due macchine remote e
  sull'host operativo, distinta fra verificato/storico/ipotesi/non verificabile.
- **Core Python** (`core/`): `config`, `db` (SQLite WAL, un solo percorso di
  scrittura), `events` (EventBus asyncio con persistenza), `logging_setup`
  (rotazione + redazione segreti), `security` (API key con digesto SHA-256, file
  0600, rotazione, throttle), `resources` (psutil + soglie), `experts` (client
  OpenAI-compatibile e `/embedding`), `model_manager` (probe, stato, gate di
  ammissione, semaforo per esperto), `toolcall` (parser XML MiniCPM), `router`
  (regole, fallback, motivazione, anteprima), `queue` (SmartQueue persistente,
  priorità, dedupe, recupero), `api` (FastAPI, 13 endpoint).
- **kovara-extension** per Pi Agent 1.5.2 con 5 strumenti: `kovara_health_check`,
  `kovara_model_status`, `kovara_select_expert`, `kovara_run_task`,
  `kovara_memory_search` (quest'ultimo dichiara onestamente la Fase 4 non fatta).
- **Script**: `bootstrap.py`, `run_core.sh`, `smoke_test.py`,
  `install_extension.sh`, `uninstall_extension.sh`, `backup.sh`, `restore.sh`.
- **Modello di unità systemd** in `systemd/kovara-core.service` (non installato).
- **Test**: 48 test pytest superati (unitari, API, coda, recupero, sicurezza,
  router, parser tool call).
- **Documentazione**: `README.md`, `docs/ARCHITECTURE.md`, `docs/MODELS.md`,
  `docs/INSTALLATION.md`, `docs/INSTALLATION_PLAN.md`, `docs/OPERATIONS.md`,
  `docs/TESTS.md`, `docs/ROLLBACK.md`, `docs/CHANGELOG.md`.

Riscontrato durante i lavori (non risolto, dichiarato):

- llama-server sulla Jetson ignora l'id modello e risponde sempre col modello
  caricato → introdotto gate sul modello servito.
- Tool calling non emesso dal server/modello attuale → parser pronto, esecuzione
  reale non verificata.
- Modello General è reasoning: con `max_tokens` bassi il `content` resta vuoto.
- Host reale = Raspberry Pi 3 da 1 GB, non la macchina da 68 GB del piano.

## Non implementato (Fasi 2-6)

Model Manager lato Jetson (SSH richiesto), swap modelli/llama-swap, esperti
Coder/Vision/OCR (nessun download), memoria ibrida Nomic+FTS5, dashboard Django,
JWT, HTTPS/WSS, backup centrali su GMKtec, notifiche multi-canale, benchmark
completi, unità systemd installate.

## 2026-11-26 — esperto immagine (role `image`) aperto sulla Jetson

- Nuovo ruolo `image` con percorso separato nella coda: `POST /sdapi/v1/txt2img`,
  validazione magic PNG, scrittura solo in `data/generated/`, descrittori
  `{path, bytes, sha256, format}` nel risultato. Nessun base64 verso Pi.
- Router: `"image": ["image"]`, nessun fallback su esperti di completamento.
  Misurato mentre il servizio era giu': task fallito con `NoExpertAvailable` e
  `kovara_select_expert(kind=image)` = "scelta: nessuna".
- `config/experts.json`: voce `image` con `model_id` reale `sd-cpp-local` letto da
  `GET /v1/models` del servizio installato (non dichiarato per ipotesi).
- Servizio `jetson-sd-server.service` (porta 8083, `MemoryHigh=4200M`,
  `MemoryMax=5200M`, `TasksMax=128`, `--weight-residency-ttl 180`). llama-swap (8080)
  e llama-embed (8081, PROTETTO) non toccati: verificato dopo ogni installazione.
- Build CUDA di stable-diffusion.cpp **senza CUTLASS** (`build-cuda-min`): con CUTLASS
  l'OOM kernel ha ucciso `cicc` a 1,73 GB (`-j3`) e 4,00 GB (`-j1`) su `cute_attention.cu`.
- Flag scelti su misura: `--offload-to-cpu --vae-tiling --mmap`. Senza `--mmap` i
  512x512/20 consecutivi fallivano con `RAM graph capacity exceeded` (12 MB disponibili
  su un arena da 1,33 GB); con questi flag 7/7 a 29,2-32,9 s e preload llama-swap intatto.
- Prestazioni misurate: CPU 45,5 s/passo (1010 s totale, 512x512/20) contro CUDA
  28,2-32,9 s per immagine. ~34x.
- Test: 137 passed sul nodo Core (11 nuovi in `tests/test_image_generation.py`).
- Estensione Pi: `kind=image` con `negative_prompt, steps, cfg_scale, width, height,
  seed, count`; helper `buildTaskBody` provato fuori da Pi. Attivo dalla prossima
  sessione Pi (le estensioni si caricano all'avvio).
- Script nuovi/corretti: `jetson_build_sd_cuda.sh` (nvcc nel PATH, cache CUDA non
  risolto rifiutata, `-j` adattivo), `jetson_install_sd_server.sh` (preflight con
  `--help` reale, restart se l'unita' era gia' attiva), `deploy_core.sh` (rsync
  `-aiR`: prima scriveva `KOVARA/experts.json` e `KOVARA/jetson/` fuori posto),
  `raspberry_setup_key.sh`, `verify_extension_transport.sh` (scenari allineati al
  Core remoto + gate `kind=image`).
- Esposizione LAN della porta 8083 senza API key: scelta dichiarata, stessa della
  Jetson per llama-swap.
