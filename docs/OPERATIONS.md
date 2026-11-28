# KOVARA — OPERAZIONI

## Processo Core sotto systemd (installato il 2026-11-25)

Dal 2026-11-25 il Core gira come servizio di sistema: **criterio 14 del master plan in parte
chiuso** (servizio attivo e abilitato al boot; il riavvio completo della macchina non e' stato
eseguito).

| Cosa | Valore reale |
|---|---|
| Unità | `kovara-core.service`, versionata in `systemd/kovara-core.service` |
| Stato | `active (running)` + `UnitFileState=enabled` (symlink in `multi-user.target.wants`) |
| Avvio | `ExecStart=/home/marco/KOVARA/.venv/bin/python /home/marco/KOVARA/scripts/core_launcher.py --exec` — il launcher costruisce il comando uvicorn dagli `Settings` (https se `KOVARA_TLS_ENABLED` e i file esistono) |
| Variabili di servizio | `KOVARA_HOST=0.0.0.0`, `KOVARA_PORT=8082`, `KOVARA_TLS_ENABLED=1`, `KOVARA_JWT_ENABLED=1` |
| Ripresa | `Restart=on-failure`, `RestartSec=5` |
| Guardie | `MemoryMax=700M`, `TasksMax=128`, `NoNewPrivileges=true`, `ProtectSystem=full`, `ProtectHome=read-only`, `ReadWritePaths=/home/marco/KOVARA/data` |
| Log | `journalctl -u kovara-core.service` + `data/logs/core.log` |
| Installazione | `sudo bash scripts/install_systemd.sh` (attende fino a 30 s che 8082 sia in ascolto) |
| Rimozione | `sudo bash scripts/uninstall_systemd.sh` |

```bash
systemctl status kovara-core.service              # stato reale
systemctl restart kovara-core.service             # riavvio gestito (sudo)
journalctl -u kovara-core.service -n 30          # log di servizio
```

**Misura reale del 2026-11-25 (ripresa dopo crash)**: `kill -9` sul pid principale 54768 →
`kovara-core.service: Scheduled restart job, restart counter is at 1` → nuovo pid 54801 e
`/health` raggiungibile in **8 s**. Nessun intervento manuale.

**Regola**: con il Core gestito da systemd, `scripts/core_ctl.py status` lo dichiara
(`gestito da: systemd (kovara-core.service)`) e `stop`/`restart` vengono **rifiutati** con il
comando systemctl da usare. Il detection viene da `/proc/<pid>/cgroup`. Fermare quel pid a mano
fa scattare il `Restart=` del service.

## Trasporto cifrato e sessioni dashboard (criterio 12, dal 2026-11-25)

Scelta dell'operatore: **HTTPS/WSS con certificato per la LAN privata + JWT con login e sessioni**.

### Certificato

```bash
.venv/bin/python scripts/make_tls_cert.py            # genera data/tls/kovara-lan.{crt,key}
.venv/bin/python scripts/make_tls_cert.py --force    # sostituisce (i client vanno rifidati)
openssl x509 -in data/tls/kovara-lan.crt -noout -subject -dates -ext subjectAltName
```

| Elemento | Valore |
|---|---|
| Tipo | EC P-256 **self-signed**, nessuna CA esterna (trust on first use) |
| Nomi validi | `localhost`, `marco-raspPy`, `192.168.1.16` + IP `127.0.0.1`, `192.168.1.16` |
| Permessi | chiave **0600**, certificato 0644, in `data/tls/` (escluso da git e dai backup) |
| Scadenza | 825 giorni (generato 2026-11-25, vale fino al 2029-02-27) — rigenerazione manuale |
| Impronta | SHA-256 `44:80:E0:D1:…:48:7D` (utile per controllare che il client ha quello giusto) |

### Client: chi deve fidarsi del certificato

| Client | Come |
|---|---|
| Script KOVARA (`core_ctl`, `smoke_test`, `load_test_core`, `verify_dashboard`, `test_pi_toolcall_loop`) | `Settings.client_targets()`: https con `data/tls/kovara-lan.crt` come CA se esiste, poi http. Nessun `verify=False` |
| `curl` all'interno di `scripts/pi_session_key.py run --` | `CURL_CA_BUNDLE` esportato automaticamente (fuori dal wrapper: `--cacert data/tls/kovara-lan.crt`) |
| Estensione Pi | trasporto **auto-rilevato** (`scripts/verify_extension_transport.sh`): `https://<host>:<port>` se esiste il CA locale (`data/tls/kovara-lan.crt`, o `KOVARA_TLS_CA_FILE`), poi `http://<host>:<port>`. `KOVARA_CORE_URL` impone invece la scelta dell'operatore (con `KOVARA_HOST`/`KOVARA_PORT` per i candidati) |
| Browser | importare `kovara-lan.crt` come autorita' di certificazione fidata, oppure accettare il warning una volta (avviso: nessun dato sensibile Oltre alla API key di login) |

`SSL_CERT_FILE` **non** viene esportato: sposterebbe il trust di default di ogni processo Python
figlio, anche per host estranei a KOVARA. `pi_session_key.py run --` esporta solo
`CURL_CA_BUNDLE`, `KOVARA_TLS_CA`, `KOVARA_BASE_URL`.

### Login e sessioni

```bash
# con il Core in https e il CA dato da pi_session_key.py run --
.venv/bin/python scripts/pi_session_key.py run -- \
  'curl -s -X POST -H "Content-Type: application/json" -d "{\"api_key\": \"$KOVARA_API_KEY\"}" https://127.0.0.1:8082/auth/login'
# -> {"token": "eyJ…", "token_type": "bearer", "session": {"principal": "…", "expires_in_s": 900, …}}

curl --cacert data/tls/kovara-lan.crt -H "Authorization: Bearer <token>" https://127.0.0.1:8082/status
```

| Parametro | Valore | Variabile d'ambiente |
|---|---|---|
| Algoritmo | HS256 | fisso (nessun `alg` accettato diverso da HS256) |
| Durata sessione | 900 s | `KOVARA_JWT_TTL_S` |
| Issuer | `kovara-core` | `KOVARA_JWT_ISSUER` |
| Secret di firma | `data/jwt.secret` 0600, 433 byte | `KOVARA_JWT_SECRET_PATH` |
| Attivazione | sessioni attive | `KOVARA_JWT_ENABLED=1` |
| TLS | attivo | `KOVARA_TLS_ENABLED=1` + file esistenti |

Regole verificate (test + servizio reale in `tests/test_auth_sessions.py`, 14 casi):

- una sessione Bearer scaduta o revoca da 401 **senza ripiegare sulla API key**;
- token manomesso, firmato con altro secret, con `alg: none`, con `alg: HS512` o con un altro
  `iss`: tutti rifiutati;
- `POST /auth/login` con chiave errata 401; dopo `login_max_failed_attempts` (3 nei test) arriva 429;
- `POST /auth/logout` revoca il `jti` fino alla scadenza; le API key non vengono toccate;
- il WebSocket accetta `token` o `api_key` nel primo frame, mai nell'URL;
- il token non compare nei log (redaction anche sulla forma `eyJ….….…`).

### Tornare indietro (rollback di questa parte)

```bash
# sistema l'unita' senza TLS/JWT e riavvia
sed -i 's/^Environment=KOVARA_TLS_ENABLED=1$/Environment=KOVARA_TLS_ENABLED=0/; s/^Environment=KOVARA_JWT_ENABLED=1$/Environment=KOVARA_JWT_ENABLED=0/' systemd/kovara-core.service
printf '%s\n' "$PASSWORD" | sudo -S -p '' bash scripts/install_systemd.sh
# la dashboard torna a usare solo la API key; il certificato resta su disco ma non viene usato
```

## Avvio e arresto del Core (modo manuale, usato per sviluppo o test)

```bash
cd /home/marco/KOVARA
.venv/bin/python scripts/core_launcher.py            # mostra il comando reale (http o https)
.venv/bin/python scripts/core_launcher.py --exec     # primo piano con il trasporto currente
# oppure in background
(nohup .venv/bin/python scripts/core_launcher.py --exec > data/logs/uvicorn.out 2>&1 &)
```

Arresto controllato (il Core chiude coda, event bus, client HTTP e DB):

```bash
.venv/bin/python scripts/core_ctl.py status      # pid + health
.venv/bin/python scripts/core_ctl.py stop
.venv/bin/python scripts/core_ctl.py start
.venv/bin/python scripts/core_ctl.py restart     # riusa gli argomenti del processo fermato
```

Perche' `core_ctl.py` e non `kill $(pgrep -f "[u]vicorn core.api")`: il parentesi-quadre
protegge solo la chiamata a `pgrep`, non il resto della riga. Il 2026-11-24 un comando che
conteneva sia il pattern sia `nohup ... uvicorn core.api:app` ha matchato **la propria shell**
e ha ucciso chi lo eseguitava insieme al Core. `core_ctl.py` legge `/proc`, considera solo
gli eseguibili `python*`/`uvicorn` e scarta pid proprio e genitore.

## Chiavi API e chiave di sessione Pi

Due meccanismi, entrambi con il valore in chiaro mai nei log e mai in git:

| Uso | Strumento | Durata |
|---|---|---|
| chiavi nominali persistenti (`kovara-local`, `kovara-extension`, ...) | `scripts/bootstrap.py` | fino a revoca esplicita |
| chiave di sessione per gli strumenti `kovara_*` di Pi | `scripts/pi_session_key.py` | scadenza automatica (default 12 h); `check` riporta la scadenza reale letta dal registro del Core |

```bash
.venv/bin/python scripts/pi_session_key.py create --hours 12
.venv/bin/python scripts/pi_session_key.py status
.venv/bin/python scripts/pi_session_key.py check
.venv/bin/python scripts/pi_session_key.py revoke
.venv/bin/python scripts/pi_session_key.py run -- 'curl -s -H "X-API-Key: $KOVARA_API_KEY" http://127.0.0.1:8082/status'
```

Il comando passato a `run` viene eseguito da bash con `KOVARA_API_KEY` già impostata nel
processo figlio: le virgolette vanno tenute per il `$KOVARA_API_KEY` (misurato: `status` e
`/memory/stats` → 200 con `run`, 401 senza).

Come funziona: `create` revoca la `pi-session` precedente, genera una chiave con
`expires_at` e la scrive in `data/kovara-session.key` (permessi 0600, cartella già esclusa
da git). L'estensione `kovara-extension` risolve la chiave **a ogni chiamata**: prima
`KOVARA_API_KEY`, poi il file, e il file viene usato solo se i permessi sono 0600. Quindi
una sessione Pi avviata senza variabili d'ambiente funziona subito, senza esportazioni e
senza `/reload`.

Regola di sicurezza: **il file non va letto con `cat`/`grep`/`read`**, né dal coordinatore
né dall'operatore. Per usare la chiave in un comando c'è `pi_session_key.py run --`, che la
imposta nell'ambiente del processo figlio senza stamparla. Con permessi più larghi di 0600
l'estensione rifiuta il file e le chiamate restano non autenticate (401).

Prove reali del 2026-11-24 (estensione aggiornata in `~/.pi/agent/extensions/kovara-extension`):

```text
[session-key] GET /health -> 200 (non richiede chiave)
[session-key] GET /experts -> 200 (accettata)
[session-key] GET /memory/stats -> 200 (accettata)

sonda node sul codice dell'estensione (quattro scenari, HTTP reale):
1) ambiente assente + file 0600 -> source=file   | /experts -> 200 ok
2) file con permessi 0644       -> chiave null   | /experts -> 401 respinto
3) file assente                 -> null
4) ambiente presente            -> source=env    | /experts -> 401 (chiave sballata respinta)

sessione Pi estemporanea senza KOVARA_API_KEY (pi --no-session --no-builtin-tools -t "kovara_*"):
kovara_health_check -> status ok, v0.1.0, RAM 345 MB liberi su 949 MB
```

Scadenza: `verify_api_key` rifiuta le chiavi con `expires_at` nel passato (`core/security.py`,
test `test_chiave_scaduta_non_accettata`). Se `status` dice scaduta, basta rilanciare `create`.

## Dashboard KOVARA Command Center (Fase 5, opzione B)

| Cosa | Dove | Autenticazione |
|---|---|---|
| **Dashboard** (11 pannelli, grafici live) | `https://127.0.0.1:8082/` o `https://192.168.1.16:8082/` | pulsante **Accedi**: API key → sessione JWT (Bearer) |
| Canale live | `WSS wss://127.0.0.1:8082/ws/live` | token di sessione **o** API key nel **primo frame** |
| Asset grafici | `https://127.0.0.1:8082/static/chart.umd.min.js` | nessuna (file statico) |
| Documentazione interattiva (Swagger) | `https://127.0.0.1:8082/docs` | pulsante Authorize → `X-API-Key` |
| Salute del processo | `https://127.0.0.1:8082/health` | nessuna |
| Stato modelli e swap llama-swap | `http://192.168.1.24:8080/ui/` | nessuna (LAN privata, altro host) |

Dal 2026-11-25 il trasporto e' **https/wss** (certificato autoprodotto: vedi la sezione
"Trasporto cifrato e sessioni dashboard"). Con `KOVARA_TLS_ENABLED=0` le stesse rotte tornano
in `http`/`ws` senza cambiare codice.

Pannelli: Overview · Hardware · Modelli · Smart Queue · Task · Memory Explorer · Log ·
Benchmark · Backup · Impostazioni · Notifiche. Controlli reali ammessi: pausa / ripresa /
annullamento task. **Nessuna shell, nessun accesso al filesystem, nessuna scrittura di
configurazione** dalla dashboard.

Scelta di implementazione (deviazione dichiarata): niente Django e **nessun secondo processo**.
Pagina statica in `core/static/dashboard.html` + Chart.js venduto localmente, WebSocket e
campionatore dentro il processo Core.

### WebSocket: come funziona e perche' cosi'

- il client apre `wss://host:8082/ws/live` e manda subito
  `{"action":"auth","token":"<jwt>"}` (sessione dashboard) oppure
  `{"action":"auth","api_key":"..."}` (client con API key): la credenziale **non passa dall'URL**
  (niente chiavi negli access log) e non viene conservata ne' nel Core ne' nel browser;
- handshake entro `ws_auth_timeout_s` (10 s), altrimenti chiusura codice 4408; chiave errata →
  frame `auth_error` + chiusura 4401 (tentativo registrato nel throttle);
- il Core **spinge**: `welcome`, `snapshot`, `resources` a ogni campione, `event` per ogni evento
  del bus, `ping` ogni `ws_heartbeat_s` (30 s);
- azioni accettate dal client: `ping`, `resample` (nuovo snapshot), `stats` (stato hub);
- protezione RAM: max **8** connessioni live e coda per client di **60** frame; se il browser e'
  lento i frame vecchi vengono scartati e il numero appare in `dropped_frames` (`/settings`).

### Metriche: cosa viene campionato e per quanto

| Parametro | Default | Env |
|---|---|---|
| intervallo campionamento | 10 s | `KOVARA_METRICS_INTERVAL_S` |
| retention serie | 86400 s (24 h) | `KOVARA_METRICS_RETENTION_S` |
| max punti per serie | 720 | `KOVARA_METRICS_MAX_POINTS` |
| campionatore | attivo | `KOVARA_METRICS_ENABLED=false` per spegnerlo |
| dashboard | attiva | `KOVARA_DASHBOARD_ENABLED=false` per spegnerla |

I campioni finiscono in `resource_samples` (unica tabella con retention). Task, eventi e memoria
**non** vengono mai eliminati dalla retention delle metriche.

Lettura diretta delle serie:

```bash
.venv/bin/python scripts/pi_session_key.py run -- \
  'curl -s -H "X-API-Key: $KOVARA_API_KEY" "http://127.0.0.1:8082/metrics/series?window_s=3600"'
.venv/bin/python scripts/pi_session_key.py run -- \
  'curl -s -H "X-API-Key: $KOVARA_API_KEY" http://127.0.0.1:8082/metrics/summary'
```

Verifica completa della dashboard (pagina, asset, autenticazione WebSocket, push, eventi di un
**task reale**, metriche, RAM del processo):

```bash
.venv/bin/python scripts/pi_session_key.py run -- \
  .venv/bin/python scripts/verify_dashboard.py --max-tokens 600
# senza usare la Jetson: --no-llm  (21/21 verifiche)
```

Esito reale del 2026-11-25: **24/24 superate**; RAM processo Core 61,1 → 62,2 MB.

Tunnel SSH per vederlo da un altro calcolatore senza aprire porte: `ssh -L
8082:127.0.0.1:8082 marco@192.168.1.16` quindi `http://127.0.0.1:8082/` sul portatile.

> La dashboard parla **ws://** perche' il Core non ha HTTPS/WSS (limite dichiarato):
> usarla solo sulla LAN privata.

## Controllo stato

```bash
curl -s http://127.0.0.1:8082/health
curl -s -H "X-API-Key: $KOVARA_API_KEY" "http://127.0.0.1:8082/experts?refresh=true"
curl -s -H "X-API-Key: $KOVARA_API_KEY" http://127.0.0.1:8082/resources
curl -s -H "X-API-Key: $KOVARA_API_KEY" http://127.0.0.1:8082/status
```

Interpretazione dell'output `/experts`:

- `healthy` → il servizio risponde a `/health`.
- `installed` → il modello è dichiarato installato (oggi solo General e Memory).
- `matches` → il modello realmente caricato sul server corrisponde all'esperto.
- `served` → modelli letti da `/v1/models`.

## Coda

```bash
curl -s -H "X-API-Key: $KOVARA_API_KEY" -H "Content-Type: application/json" \
  -X POST http://127.0.0.1:8082/tasks \
  -d '{"kind":"general","prompt":"test","dedupe_key":"ops-1"}'

curl -s -H "X-API-Key: $KOVARA_API_KEY" http://127.0.0.1:8082/tasks?status=queued
curl -s -H "X-API-Key: $KOVARA_API_KEY" http://127.0.0.1:8082/tasks/<id>
curl -s -X POST -H "X-API-Key: $KOVARA_API_KEY" http://127.0.0.1:8082/tasks/<id>/pause
curl -s -X POST -H "X-API-Key: $KOVARA_API_KEY" http://127.0.0.1:8082/tasks/<id>/resume
curl -s -X POST -H "X-API-Key: $KOVARA_API_KEY" http://127.0.0.1:8082/tasks/<id>/cancel
```

Stati: `queued`, `running`, `completed`, `failed`, `paused`, `cancelled`,
`interrupted`, `needs_review`.

### Task con immagine (Vision e OCR)

```bash
# image_path: assoluto o relativo alla cartella del Core (base_dir)
curl -s -H "X-API-Key: $KOVARA_API_KEY" -H "Content-Type: application/json" \
  -X POST http://127.0.0.1:8082/tasks \
  -d '{"kind":"vision","prompt":"descrivi le forme","image_path":"data/testimg/forme.png","max_tokens":400}'

curl -s -H "X-API-Key: $KOVARA_API_KEY" -H "Content-Type: application/json" \
  -X POST http://127.0.0.1:8082/tasks \
  -d '{"kind":"ocr","prompt":"trascrivi","image_path":"data/testimg/testo.png"}'

# anteprima: quali esperti sarebbero ammissibili PER UN TASK CON IMMAGINE
curl -s -H "X-API-Key: $KOVARA_API_KEY" -H "Content-Type: application/json" \
  -X POST http://127.0.0.1:8082/router/preview -d '{"kind":"vision","requires_image":true}'
```

Regole verificate dai test: il percorso deve stare dentro `base_dir` (o dentro
`KOVARA_IMAGE_ALLOWED_DIRS`), l'estensione deve essere ammessa e il contenuto riconosciuto
(magic bytes coerenti), dimensione massima `KOVARA_IMAGE_MAX_MB` (default 8). In coda finisce il
**percorso**, non il base64: l'immagine viene letta all'esecuzione. Un task con immagine non puo'
finire su un esperto solo testuale: il Router lo esclude con il motivo "non accetta immagini".

### Contesa di capacita' (esperto occupato) — comportamento dal 2026-11-25

Con `max_concurrency = 1` e un solo modello generativo per host, i task **si mettono in coda**:
se l'esperto o l'host sono gia' occupati il task viene **rimesso in coda senza consumare
tentativi** e pubblica `task_waiting_capacity`. Prima di questa correzione, sotto carico, 2 task su 4
finivano `failed` con `esperto occupato` (misurato con `scripts/load_test_core.py`).

| Parametro | Default | Env |
|---|---|---|
| attesa di ammissione (lock host / semaforo) | 0,5 s | `KOVARA_ADMISSION_WAIT_S` |
| attesa massima di capacita' prima di fallire | 600 s | `KOVARA_CAPACITY_WAIT_MAX_S` |
| pausa prima di rimettere in coda | 0,5 s | `KOVARA_CAPACITY_RETRY_DELAY_S` |
| tentativi massimi per errore reale | 3 | `KOVARA_MAX_ATTEMPTS` |

Perche' 0,5 s e non 5 s: con 5 s un task gia' claimato restava in attesa sul lock di host e lo
otteneva **prima** di un task piu' prioritario ancora in coda (inversione di priorita' misurata:
eseguito `C B D` con C a priorita' 1). Tornando subito in coda, la coda sceglie per priorita'.

## Test di carico (Esecuzione §21, dal 2026-11-25)

```bash
# versione breve concordata: 4 task, solo General e Coder, ~45 s di Jetson impegnata
.venv/bin/python scripts/pi_session_key.py run -- .venv/bin/python scripts/load_test_core.py

# senza campionare la Jetson via SSH (i task reali partono comunque: per prove senza modello
# usare scripts/verify_dashboard.py --no-llm)
.venv/bin/python scripts/load_test_core.py --no-jetson --json > /tmp/carico.json
```

Il test invia 4 task dal percorso reale (HTTP → coda → Router → llama-swap): un task prima in
esecuzione, poi tre in coda con priorita' 1, 9, 5. Verifica **12 punti**, tra cui: tutti completati,
essuno fallito, priorita' rispettata, nessuna sovrapposizione di chiamata al modello, nessun swap,
esperti non in mismatch, RAM minima su questo host e sulla Jetson, RSS di llama-server, RAM del
processo Core, eventi registrati.

Risultati del 2026-11-25: **12/12 in 45,2 s** · attesa in coda 0,06 / 4,84 / 15,87 / 28,15 s ·
durate chiamata 5,1-11,4 s · 16,9-18,3 token/s · **swap: nessuno** (Coder e General condividono
`coder-minicpm5-2b`) · RAM host minima 435,2 MB · RAM Jetson minima 4059,7 MB · llama-server RSS
2,82 GB · Core 58,6 MB.

### Versione estesa §21 (swap reali tra profili diversi) — dal 2026-11-25

```bash
# 5 batch, 14 task (code, general, vision con immagine, ocr con immagine), timeline llama-swap
.venv/bin/python scripts/pi_session_key.py run -- .venv/bin/python scripts/load_test_extended.py
.venv/bin/python scripts/load_test_extended.py --no-jetson --json    # senza SSH
.venv/bin/python scripts/load_test_extended.py --max-wall-s 900 --batch-timeout-s 300
```

Cosa fa di diverso: attraversa **tre profili llama-swap** (`coder-minicpm5-2b`,
`vision-minicpm-v47`, `ocr-minicpm10`) e **conta** i cambi di profilo dalla timeline di
`/running` (campionata ogni 2 s), invece di supporli. Verifica anche che le letture ausiliarie
(`/events`, `/metrics/summary`, `/settings`, `/memory/search`, `/running`) rispondano 200.

Risultati del 2026-11-25: **17/17 in 195,5 s** · 14 task `completed`, 0 failed · **12 cambi di
profilo**, caricamento ~6 s per swap (`starting` → `ready`) · **137 eventi
`task_waiting_capacity`**, nessun task fallito per attesa · RAM host minima 438,3 MB · RAM Jetson
minima 3939,2 MB · llama-server RSS massimo 2,97 GB · Core 66,06 → 69,55 MB · durata mediana:
code 8,76 s, general 27,13 s, vision 7,06 s, ocr 7,38 s.

Lettura operativa della contesa: con `max_concurrency = 1` e un solo modello generativo per host,
i task concorrenti **attendono in coda** (137 rimescolamenti in 195 s, `capacity_retry_delay_s`
= 0,5 s). Non e' un errore e non consuma tentativi; il limite reale e' `capacity_wait_max_s`
(600 s): oltre quel limite il task fallisce con `attesa di capacita' esaurita dopo N s`.

### Scadenza della chiave di sessione e motivi del 401

La chiave locale `pi-session` ha una scadenza (default 12 h con `create`). Una chiave scaduta
produce **401** e, se ripresentata, fa scattare il throttle anti brute force (**429 per
`login_lockout_seconds` = 600 s**): dal 2026-11-25 il 401 dichiara il motivo reale
(`API key mancante` / `sconosciuta` / `revocata` / `scaduta il <data>: rigenerare con
scripts/pi_session_key.py create`) per non far sembrare un guasto del trasporto HTTPS.

```bash
.venv/bin/python scripts/pi_session_key.py status            # stato e scadenza dal registro
.venv/bin/python scripts/pi_session_key.py check            # prova reale: 200/200 o motivo dichiarato
.venv/bin/python scripts/pi_session_key.py create --hours 24 # rinnovo (revoca la precedente)
```

`check` stampa ora la **scadenza reale letta dal registro del Core** (prima stampava la data del
file, che non e' la scadenza). Il throttle colpisce solo le richieste che presentano una credenziale
non valida: una chiave valida dallo stesso IP continua a passare (verificato il 2026-11-25).

## Router (anteprima senza eseguire)

```bash
curl -s -H "X-API-Key: $KOVARA_API_KEY" -H "Content-Type: application/json" \
  -X POST http://127.0.0.1:8082/router/preview -d '{"kind":"code"}'
```

## Eventi e log

```bash
curl -s -H "X-API-Key: $KOVARA_API_KEY" "http://127.0.0.1:8082/events?limit=20"
tail -50 data/logs/kovara.log
```

I segreti sono redatti dal filtro di logging. Rotazione: 8 MB × 5 copie.

Eventi utili per la diagnostica di coda: `task_created`, `task_queued`, `task_started`,
`task_completed`, `task_completed_degraded` (content vuoto dichiarato), `task_waiting_capacity`
(experto/host occupato, rimesso in coda senza consumare tentativi), `task_failed` con
`action=requeued` o `action=stop`, `resource_warning`, `expert_health_changed`,
`expert_model_mismatch` (solo quando un modello atteso non e' caricato).

## Protezione servizi

- **Nomic (Jetson 8081)**: nessun comando di arresto/modifica esiste nel Core.
  Verifica passiva: `curl http://192.168.1.24:8081/health`.
- **LFM2.5 (Jetson 8080)**: il Core non può avviarlo né fermarlo (nessun
  accesso SSH). Il gate impedisce comunque di attribuire risposte all'esperto sbagliato.
- **myllmwiki-rag (8090)** e **Strata (192.168.1.22:8080)**: nessun contatto
  operativo dal Core.

## Nodo Jetson: llama-swap (dal 2026-11-24)

Stato reale dei servizi sulla Jetson (`ssh jetson@192.168.1.24`, accesso a chiave):

| Servizio | Stato | Porta |
|---|---|---|
| `llama-swap.service` | **active + enabled** | 8080 (unico punto di accesso ai modelli generativi) |
| `llama-embed.service` (Nomic) | active + enabled — **intoccabile** | 8081 |
| `lfm25.service` | **inactive** (era già disabled: non riparte da sola) | — |

Comandi utili (eseguibili anche da questo host via HTTP per la parte lettura):

```bash
# cosa c'e' configurato e cosa e' in RAM
curl -s http://192.168.1.24:8080/v1/models | python3 -m json.tool
curl -s http://192.168.1.24:8080/running
curl -s http://192.168.1.24:8080/health

# scaricare tutti i modelli generativi (libera RAM, non tocca Nomic)
curl -s -X POST http://192.168.1.24:8080/api/models/unload

# stato lato systemd (serve il sudo della Jetson)
ssh jetson@192.168.1.24 'systemctl status llama-swap.service --no-pager | head -12'
ssh jetson@192.168.1.24 'systemctl is-active llama-embed.service'
```

Config sorgente: `config/jetson/swap.yaml` → deploy su
`/home/jetson/ai/llama-swap/swap.yaml`. Modifiche alla config richiedono reload.

**Via usata realmente (2026-11-24, senza sudo):** il processo llama-swap gira come utente
`jetson`, quindi il segnale di reload puo' essere inviato senza password:

```bash
# backup della config deployata (reversibile)
ssh jetson@192.168.1.24 'cp -n /home/jetson/ai/llama-swap/swap.yaml /home/jetson/ai/llama-swap/swap.yaml.bak-2026-11-24'
scp config/jetson/swap.yaml jetson@192.168.1.24:/home/jetson/ai/llama-swap/swap.yaml
ssh jetson@192.168.1.24 'kill -HUP $(systemctl show -p MainPID --value llama-swap.service)'
# log atteso: "received SIGHUP, reloading configuration" + "preloading model: coder-minicpm5-2b"
curl -s http://192.168.1.24:8080/v1/models | python3 -c "import json,sys; print([m['id'] for m in json.load(sys.stdin)['data']])"
curl -s http://192.168.1.24:8080/running | python3 -c "import json,sys; print([(r['model'], r['state']) for r in json.load(sys.stdin)['running']])"
ssh jetson@192.168.1.24 'journalctl -u llama-swap.service -n 6 --no-pager'   # leggibile senza sudo
```

Prova reale del 2026-11-24 (cambio preload `general-lfm25` -> `coder-minicpm5-2b`):
SIGHUP a pid 37434, `GET /running` passato da `general-lfm25 ready` a `coder-minicpm5-2b ready`
in ~10 s, `llama-swap.service` **mai riavviato** (`ActiveEnterTimestamp` invariato: 16:53:59),
`llama-embed.service` ancora `active` con `{"status":"ok"}` su 8081, 7 modelli ancora dichiarati.
RAM libera sulla Jetson: **1556 MB -> 4262 MB** (MiniCPM5-2B a ctx 8192 pesa meno di LFM2.5 a ctx 32768).
Backup della config sostituita: `/home/jetson/ai/llama-swap/swap.yaml.bak-20261124-general-lfm25`.

Misurato: il watcher stat-poll (`LLAMA_SWAP_WATCH_CONFIG`, default `true`) **non** ha applicato
la modifica entro 45 s; il SIGHUP ha ricaricato subito. Nessun servizio fermato o riavviato:
`llama-embed.service` resta `active`, nessun modello viene caricato dalla sola modifica della
config (il caricamento avviene alla prima richiesta).

Ripristino rapido in caso di config errata:

```bash
ssh jetson@192.168.1.24 'cp /home/jetson/ai/llama-swap/swap.yaml.bak-2026-11-24 /home/jetson/ai/llama-swap/swap.yaml && kill -HUP $(systemctl show -p MainPID --value llama-swap.service)'
```

### Verifiche Fase 3 (Vision/OCR) realmente eseguite

```bash
# immagini di test deterministiche (nessuna dipendenza esterna)
.venv/bin/python scripts/make_test_images.py

# download Vision/OCR sulla Jetson (con verifica sha256; SOLO dopo autorizzazione)
ssh jetson@192.168.1.24 'bash -s' < scripts/jetson_fetch_models.sh

# prova multimodale con llama-server temporaneo (terminato al termine)
.venv/bin/python scripts/jetson_verify_vision_ocr.py --which vision --image-max-tokens 1024
.venv/bin/python scripts/jetson_verify_vision_ocr.py --which ocr   # --which both per entrambe

# prova end-to-end attraverso il Core (coda + router + gate) con DB temporanea isolata
.venv/bin/python scripts/verify_vision_ocr_core.py
```

Attesa reale misurata (Orin Nano a 15W): primo caricamento di LFM3-1.7B **7,5 s**, swap
General→Coder con risposta completa **11,7 s**, swap General→Vision (1,8 GB con mmproj) completato
con risposta in **40,35 s**. Il primo task verso un modello non caricato paga quindi il costo di
swap: `timeout_s` dell'esperto deve rester sopra.

## Memoria ibrida (Fase 4)

La memoria **non passa dalla coda**: nessun modello generativo viene caricato per cercare o
indicizzare. Nomic (8081) è già un servizio attivo e viene usato solo con `POST /embedding`.

```bash
# indicizza i documenti reali del progetto nel DB reale (11 file, ~130 chunk)
.venv/bin/python scripts/index_docs.py

# indicizza in un DB temporaneo e cerca (nessun file del progetto toccato)
.venv/bin/python scripts/index_docs.py --db /tmp/prova.db \
    --paths docs/OPERATIONS.md \
    --search "come si scarica un modello dalla Jetson"

# cosa c'è in memoria (contatori, fonti, versioni, dimensioni dei vettori)
curl -s -H "X-API-Key: $KOVARA_API_KEY" http://127.0.0.1:8082/memory/stats | .venv/bin/python -m json.tool
```

```bash
# indicizzazione di un testo via API: crea una NUOVA versione, non sovrascrive
curl -s -H "X-API-Key: $KOVARA_API_KEY" -H "Content-Type: application/json" \
  -X POST http://127.0.0.1:8082/memory/documents \
  -d '{"source":"note/2026-11-24.md","text":"la Jetson è stata alimentata a 15W"}'

# ricerca ibrida (BM25 FTS5 + coseno Nomic, fuse reciproco)
curl -s -H "X-API-Key: $KOVARA_API_KEY" -X POST \
  "http://127.0.0.1:8082/memory/search?query=alimentazione+jetson+15W&limit=5" | .venv/bin/python -m json.tool

# via estensione Pi: kovara_memory_search / kovara_memory_store
```

Cosa controllare nelle risposte:

- `mode`: `hybrid` | `fts_only` | `none`. `fts_only` significa che **i vettori non c'erano**
  (servizio non raggiungibile, dimensione vettori diversa, indicizzazione senza embedding);
  `notes` lo spiega.
- `results[].score_fts_bm25`, `score_cosine`, `score_fused`: se un punteggio è `null` quella
  strada non ha contribuito, non è un "punteggio zero".
- `conflicts`: più versioni della stessa `source` sono entrambe candidate. Nessuna scelta
  automatica: va verificato a mano quale versione vale.
- `GET /memory/documents` elenca versioni e numero di chunk; `DELETE /memory/documents/{id}`
  rimuove documento, chunk, vettori e righe FTS5.

Regola non negoziabile: **nessuna indicizzazione automatica** di conversazioni o task. Si
indicizza solo quello che l'operatore manda esplicitamente.

### Politica di indicizzazione (decisione operatore 2026-11-24)

**Solo documenti versionati, su richiesta esplicita.** In pratica:

| Cosa | Indicizzato? | Come |
|---|---|---|
| `README.md`, `STATO.md`, `docs/*.md` | si, quando lo chiedi | `scripts/index_docs.py` o `kovara_memory_store` |
| esiti dei task / conversazioni | **no** | nessuna scrittura automatica, nessun job periodico |
| ri-indicizzazione programmata (cron/timer) | **no** | non installata: ogni versione nuova nasce da una richiesta |

Conseguenza accettata: la memoria può essere **più vecchia dei file**. `GET /memory/documents`
mostra versione e chunk di ogni fonte; dopo una modifica sostanziale di un documento l'operatore
chiede la ri-indicizzazione, che crea una nuova versione senza cancellare la precedente.

## General e budget token (misurato 2026-11-24)

Dal 2026-11-24 l'esperto General e' **MiniCPM5-2B** (lo stesso modello del Coder). MiniCPM5-2B
usa il thinking: con richieste lunghe puo' esaurire il budget dentro `reasoning_content`,
lasciando `content` vuoto. Misure reali sullo stesso prompt (25 punti, `finish_reason: length`):

| `max_tokens` | `content` | `reasoning` |
|---|---|---|
| 200 | 0 caratteri | 757 |
| 400 | 0 caratteri | 1566-1713 |
| 700 | 2259 caratteri (una prova su due) | 479-3177 |
| 900 (prompt corto) | `rosso` / `blu` | 465 token generati |

Il Core **dichiara** il caso invece di nasconderlo: `result.degraded =
"content_vuoto_budget_esaurito"` + evento `task_completed_degraded`. Regola operativa: per
risposte lunghe con General usare `max_tokens` >= 1500 e leggere anche `reasoning`.
Tentativi di disattivare il thinking misurati: `chat_template_kwargs {"thinking": false}`
senza effetto; `/no_think` nel system porta testo in `content` ma con **deriva linguistica**
(risposta in spagnolo) e budget comunque esaurito - non adopted.

## Limiti operativi di questa fase

- Nessun backup automatizzato: nessun job periodico. `scripts/backup.sh` e
  `scripts/verify_backup.py` vanno eseguiti a mano o da un schedulatore esterno.
- Trasporto **HTTPS/WSS attivo dal 2026-11-25** con certificato **autoprodotto**: non e' trustato
  da nessun client per default, quindi il CA va passato a mano (`--cacert`, `KOVARA_TLS_CA_FILE`,
  import nel browser). Uso ammesso: LAN privata 192.168.1.0/24. Esposizione Internet **non ammessa**
  (un self-signed senza CA pubblica non identifica il server in modo verificabile dall'esterno).
- Sessioni JWT: revoche **solo in memoria**. Un riavvio del Core perde le revoche: un token rubato
  prima del riavvio risulta valido fino alla scadenza naturale (max `jwt_ttl_s` = 900 s).
- Certificato senza rotazione automatica: scadenza dichiarata (2029-02-27), rigenerazione manuale
  con `scripts/make_tls_cert.py --force`; i client vanno rifidati della nuova impronta.
- `data/tls/` e `data/jwt.secret` **non sono nei backup** (contengono chiave privata): dopo un
  ripristino vano rigenerati e il servizio riavviato.
- Nessun retry automatico su errori di rete oltre `max_attempts` (default 3).
- Se il Core si ferma con task in esecuzione, al riavvio diventano
  `interrupted` e vengono riaccodati o marcati `needs_review`. Verificato il 2026-11-24 sul
  **processo reale** (non solo nei test automatici) con `scripts/test_restart_cycle.py`:
  13/13 verifiche critiche superate, `attempts=2`, un solo `task_completed`.

## Esperto immagine: sd-server sulla Jetson (aperto il 2026-11-26)

### Cosa fa

Un esperto nuovo, ruolo `image`, che **genera PNG** e non testo. Non e' un esperto
di completamento e **non ha fallback testuale**: `core/router.py` dichiara
`"image": ["image"]`, quindi se sd-server non c'e' il task fallisce con un motivo
dichiarato invece di finire su MiniCPM.

| elemento | valore reale |
|---|---|
| servizio | `jetson-sd-server.service` sulla Jetson, porta 8083 |
| endpoint | `POST /sdapi/v1/txt2img` (risposta `{images: [base64]}`) |
| salute | `GET /sdcpp/v1/models/status` (sd-server **non** espone `/health`: il Core usa il sondaggio alternativo e dichiara `health_probe: sd-server: GET /sdcpp/v1/models/status`) |
| uscita | PNG scritti dal Core in `data/generated/` (`image_gen_dir`), mai base64 verso Pi |
| model_id | **da leggere** da `GET /v1/models` del servizio attivo: non dichiarato per ipotesi |

### Lato Core (codice, verificato con pytest sul nodo Core)

`core/config.py` ruolo `image` + impostazioni `image_gen_dir`, `image_gen_default_*`,
`image_gen_max_mb`. `core/experts.py` `txt2img()` e `ImageGenerationResult`.
`core/queue.py` percorso separato per i task immagine: valida i magic byte PNG
(`\x89PNG\r\n\x1a\n`), scrive solo dentro `image_gen_dir`, non sovrascrive un file
esistente (aggiunge il timestamp), archivia `{path, bytes, sha256, format}` e
dichiara `degraded: nessuna_immagine_ricevuta` se il server risponde senza immagini.
`core/api.py` accetta `negative_prompt, steps, cfg_scale, width, height, seed, count`.
`config/experts.json` contiene la voce `image` con `installed: false`.

Misurazione sul nodo Core (`.venv` reale, Python 3.11.9):
`137 passed, 1 warning in 44.74s` di cui 11 prove nuove in `tests/test_image_generation.py`
(trasporto finto di sd-server: salute, match modello, scrittura PNG, default del Core,
errore del server, gate sul mismatch, nessuna sovrascrittura, router senza fallback,
validazione parametri API).

### Cosa e' stato misurato sulla Jetson (non ipotesi)

- Build CUDA con CUTLASS/CuTe **non possibile su questa macchina** con llama-swap in
  preload. Due evidenze dal journal kernel:
  - 17:56:18 `Out of memory: Killed process 16970 (cicc) anon-rss:1732716kB` (`-j3`)
  - 18:05:00 `Out of memory: Killed process 17639 (cicc) anon-rss:4005752kB` (`-j1`)
  entrambi mentre compilava `src/core/cuda/cute_attention.cu`; llama-server in preload
  occupava gia' 1,74 GB e la RAM totale e' 7607 MB.
- Build **senza CUTLASS** (`-DSD_CUDA_CUTLASS_PATH=`, cartella `build-cuda-min`): i 5
  file CUTLASS non vengono generati (`grep -c cute_attention build.make` = 0). Picco
  misurato per singola compilazione: `cicc` ~500 MB di RSS. Con `-j4` la macchina sta
  a 3,3-4,1 GB liberi.
- CMake in una cartella nuova **non trova nvcc** perche' `/usr/local/cuda-12.6/bin` non
  e' nel PATH di una sessione ssh non-login: `CMAKE_CUDA_COMPILER-NOTFOUND` +
  `Compiling the CUDA compiler identification source file "CMakeCUDACompilerId.cu" failed`.
  `scripts/jetson_build_sd_cuda.sh` ora passa `CMAKE_CUDA_COMPILER` esplicitamente e
  rifiuta di riusare una cache con CUDA non risolto.
- Baseline CPU SD1.5 Q4_0 (`sd-cli`, 512x512, 20 passi, cfg 6.0, seed 42):
  **45,5 s/passo, sampling 910 s, totale 1010 s**. Non interattivo: serve la via CUDA.
- Via CUDA misurata dopo l'installazione (Core -> sd-server, 512x512, 20 passi, cfg 6.0):
  **29,7 s** primo task (pesi da caricare), **28,2 s** a pesi caldi, poi 31,4 / 29,3 /
  31,0 s in tre task consecutivi. Rispetto alla CPU: **~34x**.
- Guasto reale incontrato e risolto. Con i pesi residenti (RSS 2,9-3,9 GB) il server
  rispondeva `HTTP 500 {"error":"line 59, column 14: diffusion compute failed"}` e nel
  journal compariva:
  `[E] RAM graph capacity exceeded. Requested 95445488 bytes, 12152832 bytes available, 1331733792 bytes`
  `[E] unet segment 1/1 (graph) failed during workspace allocation --- execution_engine.cpp:608`
  Il primo 512x512 dopo l'avvio passava, i successivi no: la RAM disponibile era scesa a
  140 MB con llama-swap (1,74 GB) e llama-embed (0,49 GB) gia' in esecuzione.
- Correzione **misurata** (istanza di test su porta 8084, stessa macchina):
  `--offload-to-cpu --vae-tiling --mmap` -> **7/7 generazioni 512x512/20 consecutive**,
  da 29,19 s a 32,91 s, RSS 3,41 GB, 1,7 GB liberi e 308 MB disponibili, preload
  llama-swap intatto (`coder-minicpm5-2b`) e llama-embed attivo. Dopo l'adozione
  nell'unita': 3 task consecutivi via Core (31,4 / 29,3 / 31,0 s), `NRestarts=0`,
  **0 righe `[E]`** nel journal, `MemoryCurrent` 2,04 GB.
  Nota: il driver di Orin dichiara `VRAM: 7607 MiB`, cioe' tutta la RAM di sistema, quindi
  i budget interni di stable-diffusion.cpp non vedono che 2,2 GB sono gia' impegnati.

### Comandi di installazione (la password non compare nei comandi)

```bash
# 1) copia dell'unita' (nessun privilegio)
scp /home/marco/KOVARA/systemd/jetson-sd-server.service jetson@192.168.1.24:/tmp/

# 2) installazione (sudo chiede il password all'operatore)
ssh -t jetson@192.168.1.24 'sudo bash -s' < /home/marco/KOVARA/scripts/jetson_install_sd_server.sh

# 3) verifiche ripetibili, senza root
ssh jetson@192.168.1.24 'bash -s' -- --verify-only < /home/marco/KOVARA/scripts/jetson_install_sd_server.sh
```

`jetson_install_sd_server.sh` prima di scrivere l'unita' verifica binario eseguibile,
modello presente, porta libera e stampa `--help` del binario (i flag di `ExecStart`
vanno confrontati con l'aiuto reale, non con la documentazione). Non tocca
`llama-swap.service` (8080) ne' `llama-embed.service` (8081, servizio protetto).

### Deploy del Core

```bash
bash /home/marco/KOVARA/scripts/deploy_core.sh --diff     # anteprima
bash /home/marco/KOVARA/scripts/deploy_core.sh --deploy   # backup core/ + sync + pytest remoto
```

`deploy_core.sh` non sincronizza `README.md`, `STATO.md` e `docs/`: il Raspberry e'
l'unico albero con git (HEAD 4252883) e li ha piu' recenti del desktop, che non e'
un repo. `data/` e `.venv` sono esclusi.

Artefatti creati per errore da una versione precedente dello script: rsync senza
`--relative` su un percorso annidato scriveva `KOVARA/experts.json` e
`KOVARA/jetson/swap.yaml` invece di `config/experts.json` e `config/jetson/swap.yaml`.
Confrontati con `md5sum` (identici agli originali) e rimossi il 2026-11-26; lo script
ora usa `-aiR`.

### Stato al 2026-11-26 (fine serata)

- [x] Core: ruolo image nel codice, voce in `config/experts.json` con `model_id`
      reale (`sd-cpp-local`, letto da `GET /v1/models`), servizio riavviato, `/experts`
      dichiara `image: healthy=true installed=true matches=true served=sd-cpp-local`.
- [x] Router senza fallback testuale, verificato quando il servizio era giu':
      `NoExpertAvailable: nessun esperto disponibile per 'image': servizio non raggiungibile`
      (journal del Core, 18:40:36 e 18:43:24) e `kovara_select_expert(kind=image)` ->
      "scelta: nessuna, image: escluso (ConnectError)".
- [x] Estensione Pi: `kind=image` + parametri di generazione, helper `buildTaskBody`
      provato senza Pi (`scripts/verify_extension_transport.sh`: 20 verifiche passate).
      Il nuovo schema pero' viene caricato alla **prossima sessione Pi**: in questa
      sessione i parametri di generazione non sono ancora nel tool caricato.
- [x] `sd-server` in ascolto su 8083 con unita' systemd abilitata (start all'avvio).
- [x] Cinque PNG reali in `data/generated/` (512x512, 355-512 KB, magic PNG verificato,
      sha256 registrato nel risultato del task). Nessun base64 verso Pi.
- [x] Baseline CPU vs CUDA riportata sopra (1010 s contro ~29-31 s).
- [ ] FLUX.2 klein 4B (4,65 GB di pesi) non provato: con questi numeri di RAM va fatto
      **dopo** aver liberato il preload llama-swap o con `--offload-to-cpu` e misura
      della RAM disponibile, non in contemporanza.
- [ ] `image_gen_default_steps = 20` a 512x512 rende l'esperto ~30 s per immagine:
      entro il `timeout_s = 900` di `config/experts.json`, ma e' il costo reale da
      considerare nelle code.
