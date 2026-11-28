# KOVARA — TEST

Framework: **pytest 9.2.0 + pytest-asyncio 1.5.0** (scelta confermata dopo
l'audit: assenti prima, installabili da PyPI, nessuna ragione per altri framework).

Esecuzione reale:

```bash
cd /home/marco/KOVARA && .venv/bin/python -m pytest
```

Ultimo esito osservato: **121 passed in ~43 s** (2026-11-25, dopo HTTPS/WSS + sessioni JWT).
Conteggio per file: api 8, auth_sessions 14, capacity 2, dashboard 12, db_queue 6, memory 12,
model_manager 11, multimodal 15, queue 9, resources 5, router 5, security 10, swap 7, toolcall 5.

## Copertura

| File | Copre |
|---|---|
| `tests/test_toolcall.py` (5) | parser XML MiniCPM5 e MiniCPM-V/OCR, CDATA, multipli, falsi positivi, forma OpenAI |
| `tests/test_security.py` (11) | generazione/verifica chiavi, digesto nel file (mai valore in chiaro), permessi 0600, rotazione, redazione, throttle, revoca di una chiave temporanea senza toccare le altre, **scadenza: chiave con `expires_in` rifiutata dopo la scadenza e stato `expired` in `list_keys`**, **`classify_key_rejection`: mancante / sconosciuta / revocata / scaduta (con data e azione), chiave valida non respinta** |
| `tests/test_resources.py` (5) | snapshot reale, soglie RAM/percentuale/disco, nessuna metrica GPU inventata |
| `tests/test_db_queue.py` (6) | WAL, dedupe, priorità, confronto-e-confronto del claim, concorrenza su claim, eventi persistiti |
| `tests/test_model_manager.py` (11) | probe reale, mismatch modello, esperto non installato, servizio offline, gate risorse + evento `resource_warning`, un solo modello per host, Nomic protetto/ammissibile, `basename_of`, estrazione vettori dal formato reale di Nomic (`[[...]]` annidato), **esperto senza modello dichiarato (`memory`, `model_id: null`) non genera `expert_model_mismatch`: nessun rumore, `validated=1` se sano** |
| `tests/test_capacity.py` (5) | **contesa di capacita'**: esperto prenotato dall'esterno → il task viene rimesso in coda **senza consumare tentativi** (`attempts` resta 0), evento `task_waiting_capacity` con `attempts_kept=0`, nessun `task_failed`, completamento dopo la liberazione; secondo caso: **limite dichiarato** `capacity_wait_max_s` superato → `failed` con errore `attesa di capacita' esaurita dopo N s` e `action=stop`; **tre casi sul Router**: contesa non mascherata dal rifiuto strutturale (`general: non accetta immagini`), esperto capace non operativo = non e' contesa, fallback provato prima di arrendersi |
| `tests/test_router.py` (5) | Coder scelto quando il modello condiviso e' servito (nessun fallback), fallback su General se il modello di Coder non e' servito, scelta prenotata, kind embeddings, fallimento con motivi espliciti |
| `tests/test_queue.py` (9) | completamento end-to-end, nessuna doppia esecuzione, tool call nel risultato, blocco su model mismatch, ripresa dopo crash, `needs_review` con tentativi esauriti, pausa/annullamento, **degradazione dichiarata** (`content_vuoto_budget_esaurito` con `finish_reason=length`, `content_vuoto` con `finish_reason=stop`) e evento `task_completed_degraded` |
| `tests/test_api.py` (9) | `/health` pubblico, 401 su 12 rotte protette (nuove `/metrics/*` e `/settings` incluse), flusso task con dedupe, azioni non valide → 409, rate limit 429, payload invalido 422, pagina `GET /` senza dati incorporati, **401 con motivo operabile: chiave scaduta (`scaduta` + `rigenerare`), sconosciuta, mancante** |
| `tests/test_multimodal.py` (15) | cartelle consentite, magic bytes vs estensione, limite dimensione, base64, descrittore immagine (path in coda, base64 letto solo all'esecuzione), routing con immagine (esclusione esperti solo testuali, fallback dichiarato), flusso Vision end-to-end con server finto multimodale |
| `tests/test_swap.py` (7) | gate quando l'host è gestito da llama-swap: servibile vs caricato, ammissione Coder dopo il caricamento, lock di host (un solo modello generativo), Nomic escluso dal lock, tool call nel risultato, **configurazione corrente: General e Coder condividono lo stesso modello (nessuno swap fra i due, lock di host mantenuto)** |
| `tests/test_memory.py` (12) | chunking markdown/codice/testo, limite `max_chars`, blocchi di codice interi, espressione FTS5 bonificata (nessuna sintassi FTS dal testo utente), pack/unpack + coseno, BM25 reale, ricerca ibrida con **entrambi** i punteggi, modalità `fts_only` dichiarata senza vettori, versionamento non distruttivo + conflitto dichiarato, cancellazione con pulizia FTS, API `/memory/documents`, `/memory/search`, `/memory/stats`, DELETE 404 |

| `tests/test_dashboard.py` (12) | pagina servita senza credenziali incorporate (nessun valore di chiave nel HTML), Chart.js servito da `/static/` (nessuna CDN), 401 su `/metrics/*` e `/settings`, campionatore che scrive davvero + serie leggibile con punti completi, retention che elimina **solo** i campioni vecchi (eventi intatti), metriche derivate da un **task reale** (`elapsed_ms`, `tokens_per_s`, `per_expert`), `/settings` senza digest di chiavi e con i limiti dichiarati, hub con **scarto di frame contato**, sessione con coda limitata e un solo scrivente, WebSocket: chiave invalida rifiutata, snapshot iniziale, push spontaneo delle risorse, ping/pong, azioni non note rifiutate, **evento `task_completed` arrivato al client** |
| `tests/test_auth_sessions.py` (14) | **criterio 12 (JWT)**: secret creato con permessi **0600** e riusato, sessione valida con scadenza corretta, **token scaduto** rifiutato, **token manomesso** rifiutato, firmato con altro secret rifiutato, **`alg: none`** e **`alg: HS512`** rifiutati, `iss` diverso rifiutato, revoca `jti` valida fino alla scadenza con pulizia delle revoche scadute, secret troppo corto rifiutato; livello API: login → Bearer ammesso sulle rotte protette, `/auth/session` dichiara `mode=jwt`, **token non presente nei log**, login con chiave errata 401 e **429 dopo i tentativi esauriti**, logout revoca e lo stesso Bearer diventa 401, token scaduto/forgiato rifiutato dalle rotte, login 503 se le sessioni non sono abilitate, WebSocket accetta `token` (`principal=session:…`) e continua ad accettare `api_key` |

I test **non** toccano la rete: `httpx.MockTransport` reproduice il comportamento
misurato del server reale (un solo modello servito, id ignorato, embedding su
8081).

## Dashboard Fase 5: test automatici + verifica reale (2026-11-25)

Test automatici: 12 (`tests/test_dashboard.py`) con esperto finto e WebSocket reale via
`TestClient` (le code asyncio girano nel portal di starlette).

Verifica reale sul Core in servizio (`scripts/verify_dashboard.py`, chiave letta da
`pi_session_key.py run --`): **24/24 verifiche superate**.

| Verifica | Misura reale |
|---|---|
| `GET /` | 200, 39.220 byte, contiene il Command Center e l'asset locale; nessun valore di chiave nel HTML |
| `GET /static/chart.umd.min.js` | 205.399 byte serviti dal Core (Chart.js 4.4.1, MIT) |
| Rotte metriche anonime | 401 |
| Serie risorse | 15 campioni persistiti in 150 s, 15 punti, `fonte=db`, intervallo 10 s |
| `not_measured` dichiarato | TTFT live, GPU, RAM/temperatura Jetson |
| Campionatore | tick 15, scritti 15 |
| Risorse reali | 446,9 MB liberi di 949 MB, CPU 31,7 %, 41,3 °C |
| Limiti dichiarati da `/settings` | `jwt=false`, `transport_encryption=false`, `min_free_ram_mb=220` |
| Benchmark | 2 run letti da `data/benchmarks`, TTFT 0,564 s / 23,54 tok/s (misurati li) |
| Backup | 6 file in `/home/marco/KOVARA-backups` |
| WebSocket senza chiave valida | `auth_error: API key mancante o non valida` |
| WebSocket autenticato | `welcome principal=pi-session heartbeat=30s`, snapshot con 5 esperti |
| Push spontaneo | frame `resources` arrivato senza richiesta del client |
| Task reale (Jetson) | `task_created → task_queued → task_started → task_completed` sul canale live |
| Esito task | MiniCPM5-2B-Q4_K_M, 139 token in 7525 ms |
| Metriche del task | presenti in `/metrics/tasks` con `elapsed_ms` e `tokens_per_s` |
| Hub | client 1, frame inviati 7, scartati 0 |
| RAM processo Core | 61,1 MB → 62,2 MB (nessun secondo processo residente) |

## HTTPS/WSS + sessioni JWT: verifica reale (criterio 12, 2026-11-25)

Servizio reale in `https` (`kovara-core.service` con `KOVARA_TLS_ENABLED=1`, `KOVARA_JWT_ENABLED=1`,
lanciato da `scripts/core_launcher.py`).

| Verifica | Comando reale | Esito |
|---|---|---|
| Suite completa | `.venv/bin/python -m pytest` | **126 passed** |
| Dashboard + sicurezza senza LLM | `scripts/pi_session_key.py run -- "…/verify_dashboard.py --no-llm"` | **41/41** |
| Dashboard + sicurezza con task reale | `…/verify_dashboard.py --max-tokens 600` | **44/44** |
| Test di carico 4 task in https | `…/load_test_core.py` | **12/12 in 42,7 s** |
| **Test di carico esteso §21 (swap reali multi-profilo)** | `…/load_test_extended.py` | **17/17 in 195,5 s** — 14 task completed, 12 cambi di profilo, 3 profili diversi |
| Estensione Pi con Core in https | `node --experimental-strip-types` su `index.ts` installato | `GET /health 200`, `GET /experts 200`, rotta inesistente `404`, senza CA errore dichiarato |
| **Trasporto estensione Pi: auto-rilevamento https → http** | `scripts/verify_extension_transport.sh --with-task` | **18/18** — https auto-rilevato senza `KOVARA_CORE_URL`, override `http://` rispettato e dichiarato, `attempts`/`candidates` negli errori, **POST senza body** (`/memory/search`, mode `hybrid`), task code `completed` (esperto `coder`) tramite il client dell'estensione |
| Controllo manuale del certificato | `openssl x509 -in data/tls/kovara-lan.crt -noout -subject -dates -ext subjectAltName` | 3 DNS + 2 IP, valido fino al 2029-02-27 |

Casi security osservati sul servizio vivo (non solo nei test): `http://` sulla porta TLS rifiutato
(`RemoteProtocolError`), `https://` **senza** il nostro CA rifiutato (`CERTIFICATE_VERIFY_FAILED`),
IP non dichiarato `127.0.0.2` rifiutato (`IP address mismatch`), IP dichiarato `192.168.1.16`
servito (200), token manomesso e forgiato 401, logout revoca (poi 401) senza toccare le API key,
esso `welcome` WebSocket con `principal=session:pi-session`, nessun token ne' API key in 93.780
caratteri di log.

**Difetto di verifica trovato e corretto**: alla prima esecuzione la prova "https senza CA rifiutato"
era **falsa** perche' il wrapper `pi_session_key.py run` esportava `SSL_CERT_FILE` puntando sul
nostro certificato (esito dichiarato: `accettato senza CA: troppo losco`). Corretto: contesto SSL
costruito su `certifi.where()` nella verifica, e `SSL_CERT_FILE` non esportato piu'. Le verifiche
successive riportano anche `SSL_CERT_FILE nell'ambiente: assente`.

## Backup e ripristino verificati (2026-11-24)

`scripts/verify_backup.py` esegue il ripristino reale in una copia isolata in /tmp e riporta
**20/20 verifiche superate**:

| Verifica | Esito |
|---|---|
| `restore.sh --force` nella copia isolata | exit 0 |
| 9 file chiave (core, config, docs, tests, STATO.md, masterplan.md) | identici al progetto in servizio (SHA-256) |
| database ripristinato | tasks 17, events 144, memory_documents 11, memory_chunks 149, memory_vectors 149 |
| `PRAGMA integrity_check` | ok |
| indice FTS5 nel database ripristinato | 3 corrispondenze esatte per "model manager swap" |
| vettori Nomic | dimensione 768 |
| restore consecutivo | database precedente conservato in `data/kovara.db.pre-<stamp>` |
| ricerca ibrida sul database ripristinato | mode=hybrid, 4 risultati; migliore `docs/BENCHMARK.md` (fused 0,0318 / bm25 -6,428 / cosine 0,7496) |
| chiavi | assenti per scelta documentata (i segreti non vanno nei backup) |

La prima esecuzione ha trovato un bug reale in `scripts/restore.sh`: mancava `mkdir -p data`, quindi
il `cp` del database falliva su una macchina senza `data/` gia creata. Corretto e riverificato.

## Tool calling con esecuzione reale del coordinatore (2026-11-24)

`scripts/test_pi_toolcall_loop.py` (ask / feed) e' diverso da `benchmark_experts.py`: lo strumento
proposto non viene eseguito dallo script, ma dal coordinatore Pi con i suoi strumenti.

| Passo | Osservato |
|---|---|
| task 1 con `tools` | `finish_reason=tool_calls`, `tool_calls_source=server`, proposta `list_core_files(path="core")` |
| esecuzione reale (Pi) | 16 file `.py` in `core/` |
| task 2 con il risultato | `finish_reason=stop`, risposta: "16 file con i nomi esatti: ..." |
| verifica anti-invenzione | 16/16 nomi reali citati + conteggio presente → **PASS** |
| budget | con `max_tokens 600` nessuna tool call (`degraded=content_vuoto_budget_esaurito`); con 1500 arriva |

## Copertura della chiave di sessione Pi (verificata il 2026-11-24)

Non ci sono test automatici sul codice TypeScript dell'estensione (niente toolchain TS nel
node), quindi la verifica e' stata fatta eseguendo quel codice reale:

| Scenario | Esito osservato |
|---|---|
| `pi_session_key.py check` contro il Core attivo | `GET /experts 200`, `GET /memory/stats 200` |
| `resolveApiKey()` con ambiente assente e file 0600 | `source=file`, `callCore /experts -> 200` |
| file di sessione con permessi 0644 | chiave `null`, `callCore /experts -> 401` |
| file di sessione assente | chiave `null` |
| `KOVARA_API_KEY` impostata con valore errato | `source=env` (precedenza), `callCore /experts -> 401` |
| sessione Pi estemporanea senza nessuna variabile (`pi --no-session --no-builtin-tools -t "kovara_*"`) | `kovara_health_check` risponde `ok` (v0.1.0) |

## Verifiche end-to-end eseguite fuori dai test automatici

1. Core avviato con uvicorn su `127.0.0.1:8082` → `/health` 200.
2. `scripts/smoke_test.py` contro i servizi reali:
   - `/experts` → General `healthy=True matches=True`, Coder/Vision/OCR `installed=False`;
   - `/resources` → RAM disponibili ~438 MB, `admitted=True`;
   - task reale completato: esperto `general`, modello servito
     `LFM2.5-8B-A1B-UD-Q3_K_M.gguf`, 64 token in 2805 ms.
3. Pi Agent 1.5.2 con `pi -e ./extension/kovara-extension/index.ts`:
   strumenti `kovara_model_status` e `kovara_run_task` eseguiti; risposta
   "rosso" provenire da LFM2.5 sulla Jetson.
4. Interrogazione SQL del database: 2 task `completed` con `notes` contenente
   la motivazione del Router e `result` con `content`/`reasoning` separati.

(I punti 1-4 sono la fotografia di Fase 1: all'epoca Vision/OCR non erano installati e il
modello servito era LFM2.5. Non sono lo stato attuale.)

## Verifiche reali del 2026-11-24 (dopo il cambio General -> MiniCPM5-2B)

1. `scripts/smoke_test.py` sul Core reale: `/experts` → General e Coder `healthy=True
   installed=True matches=True`, modello atteso `MiniCPM5-2B-Q4_K_M.gguf` per entrambi.
2. Task reale `kind=general` → `model_served=/home/jetson/ai/models/minicpm5-2b/MiniCPM5-2B-Q4_K_M.gguf`,
   `content` pieno (`rosso` / `blu`), 270 token in 14,6 s con `max_tokens 900`.
3. Task reale con `max_tokens 200` → `content` vuoto, 757 caratteri di reasoning,
   `finish_reason=length`: il Core ha dichiarato `degraded=content_vuoto_budget_esaurito` e
   emesso `task_completed_degraded` (evento visibile in `GET /events`).
4. Ricerca memoria reale: `mode=hybrid` con `bm25` e `coseno` entrambi valorizzati,
   11 documenti / 149 chunk / 149 vettori.
5. Chiavi: 9 chiavi preesistenti rimaste attive dopo due smoke test (creazione e revoca di due
   chiavi temporanee, nessuna rotazione).

## Test di carico reale sulla Jetson — eseguito il 2026-11-25 (Esecuzione §21, versione breve)
```bash
.venv/bin/python scripts/pi_session_key.py run -- .venv/bin/python scripts/load_test_core.py
```

4 task dal percorso reale (HTTP → coda → Router → llama-swap): A in esecuzione, poi C (priority 1),
B (priority 9), D (priority 5). Esito: **12/12 verifiche in 45,2 s**.

| Misura | Valore |
|---|---|
| Completati / falliti | 4/4 · 0 |
| Ordine di esecuzione | A → B(9) → D(5) → C(1) (atteso: B D C) |
| Attesa in coda | 0,06 · 4,84 · 15,87 · 28,15 s |
| Durata chiamata al modello | 5121 · 10886 · 11360 · 10819 ms, nessuna sovrapposizione |
| Throughput | 16,9-18,3 token/s |
| Swap | nessuno (`llama-swap /running` identico prima/dopo) |
| RAM minima host / Jetson | 435,2 MB / 4059,7 MB |
| RSS llama-server massimo | 2,82 GB (limite cgroup 6 GB) |
| RAM processo Core | 58,6 MB |
| Eventi `task_*` nella finestra | 73 |
| Degradati dichiarati | 1 (`content_vuoto_budget_esaurito`) |

Il test ha trovato **due difetti reali**, poi corretti e coperti da test: (1) sotto contesa i task
`failed` con `esperto occupato` invece di attendere; (2) inversione di priorita' con
`admission_wait_s = 5 s` (primo esito: eseguito `C B D`). Prima del fix: 2 task su 4 falliti.

## Test di carico esteso con swap reali — eseguito il 2026-11-25 (Esecuzione §21, versione estesa)

```bash
.venv/bin/python scripts/pi_session_key.py run -- .venv/bin/python scripts/load_test_extended.py
.venv/bin/python scripts/load_test_extended.py --no-jetson --json   # senza SSH, stessa coda
```

Piano: 5 batch, 14 task (code, general, vision con immagine, ocr con immagine). Dentro ogni batch
i task sono inviati insieme (concorrenza reale sulla coda); tra un batch e l'altro si aspetta il
completamento, cosi' l'ordine atteso e' verificabile. La timeline dei profili in RAM sulla Jetson
viene da `llama-swap /running`, campionato ogni 2 s: i cambi sono **contati**, non supposti.

| Verifica | Misura reale |
|---|---|
| Esito | **17/17 verifiche in 195,5 s** |
| Task | 14 inviati, 14 `completed`, 0 failed, 0 timeout |
| Profili visti in `/running` | `coder-minicpm5-2b`, `vision-minicpm-v47`, `ocr-minicpm10` |
| Cambi di profilo misurati | **12**, ognuno con transizione `starting` → `ready` (~6 s di caricamento) |
| Coerenza modello/esperto | 14/14 (`MiniCPM-V-4_7-1B` su vision, `MiniCPM-OCR-1_0` su ocr) |
| Attese di capacita' | **137 eventi `task_waiting_capacity`**, 0 task falliti per attesa |
| Priorita' | rispettata nei 3 batch con contesa reale; esclusi (e dichiarati) i task con `queue_wait < 1 s`, che non hanno competuto |
| Sovrapposizione chiamate al modello | nessuna |
| RAM minima host / Jetson | 438,3 MB / 3939,2 MB |
| RSS llama-server massimo | 2,97 GB (limite cgroup 5,8 GB) |
| RSS processo Core | 66,06 → 69,55 MB |
| Durata mediana per kind | code 8,76 s · general 27,13 s · vision 7,06 s · ocr 7,38 s |
| Token/s | ~17-18 per MiniCPM5-2B; ~1,0-1,4 per vision/ocr (poche token, modello piccolo) |
| Servizio protetto | `llama-embed.service` e `llama-swap.service` ancora `active` dopo il test |
| Non misurato (dichiarato) | TTFT (nessuno streaming nel Core); costo di swap 'puro' separato dalla generazione |

Prima esecuzione: **14/16** e un task vision `failed` dopo 3 tentativi (difetto di
classificazione della contesa in `core/router.py`, poi corretto: vedere CHANGELOG 0.7.1). Due
verifiche erano difetti dello script di prova (corpo JSON al posto di query parameter su
`POST /memory/search`, confronto di priorita' tra batch diversi): corretti e ora il test
dichiara anche lo stato HTTP di ogni lettura ausiliaria.

## Test di riavvio del Core (processo reale) — eseguito il 2026-11-24

```bash
.venv/bin/python scripts/test_restart_cycle.py --max-tokens 400 --settle 4
```

Esito reale (tre esecuzioni, una con correzioni intermedie dello script):

| Verifica | Misura |
|---|---|
| task osservato in `running` prima del SIGTERM | `attempts=1` |
| Core non raggiungibile dopo il SIGTERM | 0,5 s |
| stato del task nel DB con Core spento | `running` (nessun completamento fittizio) |
| Core di nuovo attivo | 9,1-9,6 s dal SIGTERM |
| eventi di recovery | `task_interrupted` + `task_recovered action=requeued` |
| esito finale | `completed`, `attempts=2`, `task_started=2`, `task_completed=1` |
| nessun duplicato | 1 riga con il `dedupe_key` del test |
| **giudizio** | **13/13 verifiche critiche superate** (1 informativa: budget del modello) |

Nota emersa dal test: il campo `notes` del task conserva la **motivazione del Router**; i
marcatori `[claim:*]` scritti dal claim vengono sovrascritti da `update_task(notes=...)` in
`core/queue.py`. Il conteggio degli tentativi si verifica dagli eventi `task_started`, non da `notes`.

## Test non ancora eseguiti (non dichiararli fatti)

- ~~Test di carico~~ **eseguito il 2026-11-25 in entrambe le versioni**: breve (4 task, 12/12) ed
  estesa §21 con swap reali multi-profilo (14 task, 17/17, sezione sopra).
- Test di riavvio completo della **macchina** — non eseguito. Il riavvio del **processo Core**
  con task in corso e' invece stato eseguito sul servizio reale il 2026-11-24 (sezione sopra).
- Test di rollback llama-swap (`scripts/jetson_rollback_llama_swap.sh`) — **mai eseguito**
  (richiede root sulla Jetson).
- Test di sicurezza di rete (nessun servizio esposto su Internet; nessun test penetrativo).
- **Render della dashboard in un browser reale** — **non eseguito**: cio' che e' stato verificato
  e il protocollo (HTML servito, asset, WebSocket, autenticazione, push, eventi, metriche,
  trasporto https, login JWT). L'effettiva resa grafica dei grafici Chart.js su schermo non e'
  stata osservata dal coordinatore: va aperta dall'operatore su **`https://192.168.1.16:8082/`**,
  accettando/importando il certificato autoprodotto e usando il pulsante **Accedi**.
- **`/reload` di Pi per l'estensione aggiornata** — non eseguito dal coordinatore: il file
  installato e' stato sostituito e provato con node, ma Pi carica le estensioni all'avvio.

Gia' eseguiti (non rimetterli in questa lista):

- Backup e ripristino reale: **31/31** (`scripts/verify_backup.py`, 2026-11-25, dopo la Fase 6:
  include `core/auth_jwt.py`, `scripts/core_launcher.py`, `scripts/make_tls_cert.py`,
  `tests/test_auth_sessions.py`).
- Tool calling con esecuzione reale dello strumento da parte del coordinatore: **PASS**
  (`scripts/test_pi_toolcall_loop.py`, 2026-11-24).
- Dashboard end-to-end sul Core in servizio: **44/44** in https/WSS con task reale
  (`scripts/verify_dashboard.py`, 2026-11-25; in http era 24/24).
