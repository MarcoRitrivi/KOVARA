# KOVARA — ARCHITETTURA (stato FASE 1-6 + swap modelli sulla Jetson)

> Progetto **chiuso il 2026-11-25** (tag `v1.0.0`). Le FASI 1-6 sono completate e verificate;
> FASE 5 = dashboard servita dal processo Core (opzione B, niente Django). Stato reale e limiti
> accettati: `STATO.md`, sezione **CHIUSURA**.

## Vista d'insieme

```text
        Pi Agent 1.5.2 (Qwen Flash Next / Strata)      Browser (LAN privata)
                 │  kovara-extension (6 strumenti)            │  HTTPS + WSS
                 ▼                                            ▼
   KOVARA Core  — FastAPI 0.0.0.0:8082  (questo host, un solo processo, TLS autoprodotto)
   ├── Router SMART ──► ModelManager (gate) ──► ResourceMonitor (psutil)
   ├── SmartQueue (asyncio + SQLite WAL, 1 worker per host Jetson)
   ├── EventBus (asyncio, eventi persistiti) ──► DashboardHub / DashboardSession (WS live)
   ├── MetricsCollector (campione risorse ogni 10 s → resource_samples, retention 24 h)
   ├── web.py + core/static/ (Command Center + Chart.js venduto localmente)
   ├── Security (API key digesto SHA-256, throttle, redazione log)
   ├── auth_jwt (HS256, ttl 900 s, revoca jti in memoria) + data/tls (certificato LAN)
   └── ExpertClient (httpx) ──► llama-swap Jetson :8080 ─► llama-server (1 modello per volta)
                            └► Nomic Jetson :8081 (protetto, sola lettura)
```

## Flusso di un task

1. `POST /tasks` (API key) → `SmartQueue.enqueue` → riga SQLite `status=queued`, evento `task_created`.
2. Worker asyncio: `claim_next_task` con confronto-e-confronto (nessun doppio possesso).
3. `Router.select(kind, requested)` → catena candidati → `ModelManager.admit(nome)`:
   - probe `/health`;
   - se l'endpoint e` llama-swap: `/v1/models` (modelli **servibili**, alias inclusi)
     + `/running` (modelli **caricati** in RAM) → `swap_managed` / `swap_loaded`;
   - se e` llama-server diretto: `/v1/models` (elenca solo il modello caricato);
   - confronto con l'esperto richiesto (basename);
   - `installed` (nessun modello fantasma);
   - soglie ResourceMonitor (RAM, percentuale RAM, disco);
   - semaforo per esperto **e lock per host**: due esperti generativi sullo stesso
     host non partono insieme (lo swap scaricherebbe il modello in uso).
4. `ExpertClient.chat` → `/v1/chat/completions` (con `tools` se il task li ha).
5. Verifica post-risposta: `model` restituito = modello atteso, altrimenti `model_mismatch` → task fallito.
6. Tool call: quelle **strutturate restituite dal server** (`finish_reason: tool_calls`)
   hanno priorita'; `toolcall.parse_mini_cpm` resta fallback per i modelli che emettono
   XML nel testo. `tool_calls_source` indica quale via ha prodotto le chiamate.
   **Le chiamate non vengono eseguite dal Core**: nessuna shell, nessun accesso ai file;
   la decisione di applicarle resta di Pi Agent.
7. Esito: `completed` / `failed` (con requeue fino a `max_attempts`), evento, metriche (token, ms).

## Memoria ibrida (Fase 4) — `core/memory.py`

Non passa dalla coda: è un percorso separato, perché Nomic è un **servizio già attivo** e non un
modello da swap.

1. **Chunking adattivo** (`chunk_text`): markdown per sezioni (`#`/`##`, intestazione replicata
   nel chunk), codice per `def`/`class` con blocchi di codice **mai spezzati**, testo per
   paragrafi e frasi. `max_chars` configurabile (default 1200, sovrapposizione 120 caratteri
   quando una frase lunga viene spezzata).
2. **Due indici sulla stessa tabella di chunk**:
   - `memory_fts` (SQLite **FTS5**, rank BM25) → nomi, codici, identificativi, errori;
   - `memory_vectors` (vettori Nomic 768 dim, salvati come JSON) → semantica.
3. **Fusione**: Reciprocal Rank Fusion, `score = 1/(60+rank_fts) + 1/(60+rank_cosine)`. Le due
   strade producono scale incomparabili (BM25 è negativo, il coseno 0..1), quindi si fondono le
   *classifiche*, non i punteggi.
4. **Versioni**: ogni indicizzazione crea un documento nuovo (`version = max+1`) e segna il
   precedente `superseded_by`. Le versioni vecchie restano cercabili; se compaiono insieme, la
   risposta riporta `conflicts` con le versioni coinvolte.
5. **Onestà sul mode**: `mode` vale `hybrid` (entrambi gli indici hanno partecipato), `fts_only` (nessun
   vettore compatibile) o `none`. Se l'embedding non è disponibile, l'indicizzazione **non
   fallisce**: i chunk restano indicizzati testualmente e la risposta lo dichiara in `notes`.
6. **Nessuna scrittura concorrente**: tutte le `INSERT`/`DELETE` della memoria passano dai metodi
   di `core/db.py` sotto `_write_lock`, come il resto del Core.

## Scelte di design e perché

- **SQLite + WAL, una sola connessione, un lock di scrittura**: niente conflitti fra processi; il DB non contiene file pesanti.
- **Niente Redis**: coda ed eventi in-process, persistenza SQLite.
- **Gate sul modello servito**: misurato in audit che llama-server accetta qualsiasi `model` e risponde comunque col modello caricato. Senza gate il Router otterrebbe risposte attribuite all'esperto sbagliato.
- **Con llama-swap la prova cambia**: `/v1/models` elenca anche i modelli scaricati, quindi il gate distingue *servibile* (dichiarato) da *caricato* (`/running`) e la verifica definitiva avviene sul campo `model` della risposta.
- **`installed: false`** per gli esperti non scaricati: il Core rifiuta il task invece di fingere.
- **Trasporto cifrato sulla LAN (dal 2026-11-25)**: uvicorn con certificato **self-signed** EC P-256
  generato da `scripts/make_tls_cert.py` (openssl, nessuna libreria nuova), chiave 0600 in `data/tls/`.
  Nessuna esposizione Internet. Scelta dichiarata: nessun costo di CA/dominio; prezzo = trust manuale
  del CA su ogni client. `scripts/core_launcher.py` costruisce il comando uvicorn dagli `Settings`,
  cosi' http e https restano la stessa unita' systemd.
- **Due livelli di autenticazione, non uno**: API key (digesto SHA-256) per i client macchina
  (estensione Pi, script) e **sessione JWT HS256** (`POST /auth/login`, ttl 900 s, `iss=kovara-core`,
  revoca `jti`) per la dashboard. Una sessione scaduta da 401 **senza ripiegare sulla API key**: i due
  meccanismi restano distinti e verificabili. I tentativi di login usano lo stesso throttle delle API key.
- **Dashboard dentro il processo Core (opzione B)**: niente Django e nessun secondo processo
  residente. Misura che ha deciso: 447-513 MB liberi su 949 MB con soglia `min_free_ram_mb=220`.
  Deviazione dichiarata dal master plan (§15 prevedeva Django), reversibile: la pagina e' HTML/JS
  statico servito da FastAPI.
- **WS con autenticazione nel primo frame**: `{"action":"auth","token": "…"}` oppure
  `{"action":"auth","api_key":"…"}`. La credenziale non finisce nell'URL (niente chiavi negli
  access log), non viene conservata nel Core e, nella dashboard, non viene piu' salvata nel browser.
- **Code live limitate**: max 8 client, 60 frame per client, frame scartati contati (`dropped_frames`).
  Una pagina aperta non puo' far crescere la RAM del Core.
- **Retention solo per le serie di risorse**: `resource_samples` e' l'unica tabella con pulizia
  automatica (24 h). Task, eventi e memoria non vengono mai eliminati dal campionatore.

## Limiti noti di questa fase

- Il Core è un singolo processo: scalabilità orizzontale non prevista.
- **WebSocket dashboard cifrato (wss) dal 2026-11-25**: distribuisce eventi, campioni e snapshot.
  Il certificato e' autoprodotto: ogni client deve fidarsi esplicitamente di esso. Il criterio 12 e'
  chiuso nella parte "HTTPS/WSS + JWT con login e sessioni"; l'uso fuori dalla LAN resta non ammesso.
- **Revoche JWT in memoria**: un riavvio del Core le perde; un token rubato resta valido fino a
  `jwt_ttl_s` (900 s). Nessun refresh token: la dashboard ri-accede con la API key.
- **TTFT non misurato nei task live**: il Core non fa streaming. Il TTFT esiste solo dove e'
  stato realmente misurato (benchmark sulla Jetson). Le serie dichiarano `not_measured`.
- **Resa grafica della dashboard non osservata in un browser**: verificato il protocollo
  (HTML, asset, WS, autenticazione, push, eventi, metriche), non i pixel su schermo.
- La memoria ibrida è collegata e misurata, ma **non apprende da sola**: niente indicizzazione
  automatica di conversazioni o task. Si indicizza solo ciò che l'operatore manda.
- I vettori sono JSON nel DB: ~3 KB per chunk a 768 dimensioni, nessuna quantizzazione.
- Nessuna cache dei vettori di query: ogni `POST /memory/search` fa una chiamata `POST /embedding`.
- `max_concurrency` per esperto è 1 e il lock di host impedisce due esperti generativi in parallelo: la Jetson serve un modello generativo per volta.
- Il ResourceMonitor misura solo questo host. Per la Jetson le misure sono state prese a mano via SSH (RAM 7,4 GiB, 1,6 GiB liberi con LFM2.5 attivo, 4,97 GB RSS) ma **non c'è monitoraggio continuo**: il limite è il `MemoryMax=6000M` del cgroup di `llama-swap.service`.
- Il primo task verso un modello non caricato paga il costo di swap (7,5-11,7 s misurati).
