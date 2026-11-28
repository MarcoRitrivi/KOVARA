# KOVARA Intelligence Engine

**One Core. Many Minds.**

Stato: **progetto CHIUSO il 2026-11-25 (tag `v1.0.0`)** — FASI 1-6 implementate e verificate
(Foundation, Model Manager + llama-swap, esperti General/Coder/Vision/OCR, memoria ibrida Nomic +
FTS5, **dashboard live nel processo Core**, hardening: systemd, backup, carico, HTTPS/WSS + JWT,
**riavvio completo della macchina con task in corso: esito VALIDO**). 16/16 criteri di completamento
chiusi (il rollback del criterio 15 e' **documentato e reversibile, non eseguito per scelta**).
Limiti accettati e fuori scope: `STATO.md`, sezione **CHIUSURA**. Il Core **resta attivo** come
strumento (`kovara-core.service`, `active` + `enabled`).
Dashboard: deviazione dichiarata dal piano (Django → dashboard nel processo Core), reversibile.
Lingua: italiano. Core: Python 3.11 / FastAPI / SQLite / asyncio.

## Cosa esiste adesso (verificato)

| Componente | File | Verifica |
|---|---|---|
| KOVARA Core + API FastAPI | `core/api.py` | servizio `kovara-core.service` su **`https://0.0.0.0:8082`**, `/health` → 200 |
| Smart Queue asyncio persistente | `core/queue.py` | task reali completi, ripresa dopo riavvio |
| Event Bus asyncio | `core/events.py` | eventi persistiti e consultabili via `/events` |
| Router SMART con fallback | `core/router.py` | selezione + motivazione registrata sul task |
| Model Manager con gate | `core/model_manager.py` | probe reali su Jetson, rifiuto se modello non caricato |
| Database SQLite (WAL) | `core/db.py` | 121 test + query reale sui task |
| Resource Monitor | `core/resources.py` | snapshot psutil reali, soglie di ammissione |
| Campionatore metriche + serie storiche | `core/metrics.py` | 15 campioni in 150 s nel DB reale, retention 24 h |
| **Dashboard Command Center** (11 pannelli, Chart.js locale) | `core/static/dashboard.html` + `core/web.py` | **44/44** verifiche reali (`scripts/verify_dashboard.py`, in https con task reale) |
| WebSocket live (auth nel primo frame, `wss`) | `core/dashboard.py` + `WS /ws/live` | welcome con `session:…`, snapshot, push risorse, eventi di task reale |
| **HTTPS/WSS** (certificato LAN autoprodotto) | `scripts/make_tls_cert.py`, `scripts/core_launcher.py`, `data/tls/` | http rifiutato sulla porta TLS, https senza CA rifiutato, IP fuori SAN rifiutato |
| **Sessioni JWT dashboard** (`/auth/login`, `/auth/logout`, `/auth/session`) | `core/auth_jwt.py` | HS256 ttl 900 s, revoca jti, token manomesso/scaduto/forgiato → 401 |
| Sicurezza (API key, rate limit, redazione) | `core/security.py` | 401/429 verificati, file chiavi 0600 |
| Logging con redazione | `core/logging_setup.py` | filtro sui segreti, rotazione file |
| Parser tool call XML | `core/toolcall.py` | 5 test sui due formati MiniCPM |
| Task con immagine (Vision/OCR) | `core/images.py` | 15 test + prova reale: Vision 4/4, OCR 2/2 |
| Model Manager llama-swap-aware | `config/jetson/swap.yaml` + `core/model_manager.py` | 7 profili sulla Jetson, swap on-demand misurato, reload config via SIGHUP |
| kovara-extension (Pi Agent) | `extension/kovara-extension/index.ts` | test reale con Pi 1.5.2: task eseguito sulla Jetson |
| Memoria ibrida (chunking + BM25 FTS5 + coseno Nomic) | `core/memory.py` | 12 test + indicizzazione reale: 130 chunk, 130 vettori dim 768, ricerca `mode=hybrid` |

Prova end-to-end eseguita: Pi Agent → `kovara_run_task` → Core → coda → Router →
`http://192.168.1.24:8080` (LFM2.5-8B-A1B) → risposta "rosso", 64-200 token,
modello servito verificato nel task.

## Cosa NON esiste ancora

- ~~HTTPS/WSS~~ e ~~JWT~~: **implementati e verificati il 2026-11-25** (criterio 12 chiuso nella
  parte scelta: HTTPS/WSS con certificato LAN + sessioni JWT con login e logout).
- **Certificato self-signed**: nessun client lo fidanza per default. Vano importato nel browser o
  passato come CA (`--cacert`, `KOVARA_TLS_CA_FILE`). Esposizione Internet: **non ammessa**.
- **Revoche JWT solo in memoria**: un riavvio del Core le perde (limite dichiarato, non nascosto).
- Nessuna rotazione automatica del certificato (scadenza 2029-02-27, `--force` manuale).
- Unità systemd KOVARA: **installata il 2026-11-25** (`kovara-core.service`, `active` + `enabled`).
  Misura: `kill -9` sul pid → ripartenza automatica con health in 8 s. Resta da testare il riavvio
  completo della macchina.
- Test di carico sulla Jetson: **eseguito il 2026-11-25 in entrambe le versioni**.
  Breve (`scripts/load_test_core.py`): **12/12 in 42,7 s** in https, nessuno swap (Coder e General
  condividono lo stesso modello). Estesa §21 (`scripts/load_test_extended.py`): **17/17 in 195,5 s**,
  14 task completed, **12 cambi di profilo reali** su 3 profili (coder, vision, ocr), 137 attese di
  capacità senza fallimenti, priorità rispettata nei batch in contesa.
- Test di riavvio della macchina: **eseguito e VALIDO il 2026-11-25 22:20** (criterio 14 chiuso):
  riavvio con 3 task aperti, servizio `active`+`enabled` al boot, `task_interrupted` →
  `task_recovered requeued` → conclusione con `attempts=2`, 0 duplicati, `verify_post_reboot.py`
  **18/18**. Rollback llama-swap (`scripts/jetson_rollback_llama_swap.sh`): **mai eseguito per scelta**
  (eseguirlo oggi toglierebbe Coder/Vision/OCR serviti); procedura e backup `swap.yaml.bak-*` pronti.
- **Gate risorse nei ~30 s dopo il boot**: `NoExpertAvailable` a ripetizione e `failed` dopo 3 tentativi
  (caso reale `1c2045b5`). Limite **accettato alla chiusura**, non risolto.
- Render della dashboard osservato in un browser reale: **non verificato dal coordinatore** (verificati HTML servito, asset, WebSocket, autenticazione, login JWT, push, eventi, metriche). Va aperta su `https://192.168.1.16:8082/`.
- Esperti con accesso a shell o file: **inesistenti per scelta**. Gli esperti restituiscono solo testo.

## Avvio rapido

```bash
cd /home/marco/KOVARA
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # già fatto
.venv/bin/python scripts/bootstrap.py            # crea data/kovara.db e la API key
.venv/bin/python scripts/core_launcher.py --check # trasporto currente (https se data/tls esiste)
.venv/bin/python scripts/core_launcher.py --exec  # core su 0.0.0.0:8082 (LAN privata; servizio systemd)
.venv/bin/python scripts/smoke_test.py           # verifica contro i servizi reali
.venv/bin/python -m pytest                       # 121 test
.venv/bin/python scripts/pi_session_key.py run -- \
  .venv/bin/python scripts/verify_dashboard.py   # dashboard + https + JWT: pagina, WS, eventi, metriche (44/44)
.venv/bin/python scripts/benchmark_experts.py --trials 2   # benchmark §21 (tool calling eseguito)
scripts/install_extension.sh                     # estensione Pi (rimovibile)
.venv/bin/python scripts/pi_session_key.py create            # chiave di sessione per gli strumenti kovara_*
.venv/bin/python scripts/pi_session_key.py check             # prova reale della chiave contro il Core
```

## Struttura

```text
KOVARA/
├── AUDIT_REPORT.md          Fase Zero: dati verificati, rischi, autorizzazioni necessarie
├── core/                    Core Python (api, db, queue, events, router, model_manager,
│                            resources, metrics, dashboard, security, auth_jwt, logging_setup,
│                            toolcall, config, memory, images, experts, web)
├── core/static/             dashboard.html + chart.umd.min.js (Chart.js 4.4.1, MIT) + NOTICE
├── config/experts.json      definizione esperti (nessun segreto)
├── extension/kovara-extension/   estensione Pi Agent (6 strumenti)
├── scripts/                 bootstrap, core_launcher (http/https), make_tls_cert, core_ctl,
│                            smoke_test, benchmark_experts, load_test_core, load_test_extended,
│                            index_docs,
│                            verify_vision_ocr_core, verify_dashboard, verify_backup,
│                            test_pi_toolcall_loop, pi_session_key, jetson_*, test_restart_cycle,
│                            install/uninstall extension + systemd
├── systemd/                 unità kovara-core.service (INSTALLATA il 2026-11-25)
├── tests/                   pytest: unitari, API, coda, recupero, sicurezza, sessioni JWT,
│                            router, multimodale, swap, memoria, dashboard
└── docs/                    ARCHITECTURE, MODELS, BENCHMARK, INSTALLATION, OPERATIONS,
                             TESTS, ROLLBACK, CHANGELOG, INSTALLATION_PLAN
```

`data/` (database, log, chiavi) non è versionato.

## Prossimi passi (in ordine)

1. ~~Chiudere i criteri 7 e 9~~ **chiusi il 2026-11-24**: tool calling con esecuzione reale del
   coordinatore (`scripts/test_pi_toolcall_loop.py`, PASS 16/16 nomi reali) e ripristino verificato
   (`scripts/verify_backup.py`, 20/20; corretto un bug in `scripts/restore.sh`).
2. ~~Unità systemd KOVARA installata~~ **fatta il 2026-11-25** (`scripts/install_systemd.sh` con
   sudo): `kovara-core.service` `active` + `enabled`. `core_ctl.py` riconosce il pid gestito da
   systemd e rifiuta di fermarlo. Resta il test di riavvio della macchina (criterio 14).
3. ~~Test di carico reale sulla Jetson~~ **eseguito il 2026-11-25** in versione breve (12/12) ed
   estesa §21 con swap reali multi-profilo (17/17, 14 task, 12 cambi di profilo)
   (`scripts/load_test_core.py`, 12/12): ha trovato e fatto correggere due difetti reali — task
   `failed` invece di attendere l'esperto libero, e inversione di priorità. Resta il rollback
   llama-swap da provare in ambiente controllato (`scripts/jetson_rollback_llama_swap.sh`, richiede
   root sulla Jetson). **Il test di riavvio del Core è stato eseguito sul processo reale il 2026-11-24**
   (`scripts/test_restart_cycle.py`, 13/13 verifiche).
4. ~~Fase 5 dashboard~~ **implementata e verificata il 2026-11-25 (opzione B)**: dashboard +
   WebSocket + grafici dentro il processo Core (`core/static/dashboard.html`,
   `core/metrics.py`, `core/dashboard.py`), **nessun secondo processo** (misura reale: 447-513 MB
   liberi con soglia `min_free_ram_mb=220`). Deviazione dal piano dichiarata e reversibile.
5. ~~JWT + HTTPS/WSS (criterio 12)~~ **implementati e verificati il 2026-11-25**: certificato LAN
   autoprodotto (`scripts/make_tls_cert.py`), servizio lanciato da `scripts/core_launcher.py` con
   `KOVARA_TLS_ENABLED=1` e `KOVARA_JWT_ENABLED=1`, `core/auth_jwt.py` (HS256, ttl 900 s, revoca),
   login nella dashboard **senza** conservare la API key nel browser. Verifiche: 126 test,
   **41/41** senza LLM e **44/44** con task reale, carico breve **12/12**, carico esteso §21
   **17/17** (14 task, 12 swap reali). Da fare: `/reload` di Pi per l'estensione aggiornata e
   resa grafica osservata in un browser.
5. Gli strumenti `kovara_*` di Pi non richiedono più esportazioni manuali: usano la chiave di
   sessione 0600 creata da `scripts/pi_session_key.py` (verificato con una sessione Pi reale il
   2026-11-24).
4. Memoria: politica decisa dall'operatore il 2026-11-24 — **solo documenti versionati, su
   richiesta esplicita**. L'apprendimento resta **esplicito**: nessuna indicizzazione automatica.
5. Eventuale quantizzazione/compressione dei vettori se la memoria cresce.

Stato del servizio in questo momento: Core in servizio come **`kovara-core.service`** (systemd,
`active` + `enabled`) su **`https://0.0.0.0:8082`** con certificato autoprodotto e sessioni JWT
attive. Gestione: `systemctl status|restart|stop kovara-core.service` (con sudo);
`.venv/bin/python scripts/core_ctl.py status` lo dichiara e ne rifiuta l'arresto manuale.

## Regole rispettate

- Nomic (Jetson 8081) **mai toccato**: è un servizio attivo gestito a parte. Il Core lo usa solo
  con `GET /health` e `POST /embedding` (sola lettura); non entra nella coda e non viene swapped.
- Provider Strata, `models.json` e `settings.json` di Pi Agent **non modificati**.
- Nessuna porta esposta su Internet: il Core ascolta su `0.0.0.0:8082`, quindi sulla LAN
  privata 192.168.1.0/24 (decisione dell'operatore, 2026-11-24). Nessuna esposizione verso
  Internet; tutte le rotte tranne `/health` richiedono API key.
- Nessun subagente invocato.
- Nessun modello scaricato senza autorizzazione esplicita. I download effettuati il 2026-11-24
  (MiniCPM5-2B, MiniCPM-V-4.7-1B, MiniCPM-OCR-1.0) sono stati autorizzati e hanno sha256 verificato.
- Nessun servizio esistente interrotto senza necessità: `llama-embed.service` (Nomic, 8081) non è
  mai stato fermato né ricaricato. **Incidente registrato**: `myllmwiki-rag.service` è stato
  terminato da un comando mal formato del coordinatore (vedi `docs/CHANGELOG.md`).
