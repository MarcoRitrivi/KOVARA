# KOVARA — AUDIT_REPORT (FASE ZERO)

**Data audit:** 2026-11-23 (orari locali del sistema verificato)
**Host esecutore dell'audit:** `marco-raspPy` (192.168.1.16)
**Modalità:** read-only. Nessuna installazione, nessuna modifica di file, servizi, porte o configurazioni.
**Stato:** COMPLETO per l'host locale e per i servizi HTTP esposti. PARZIALE per i sistemi interni di 192.168.1.22 e 192.168.1.24 (nessuna credenziale SSH disponibile).

Legenda usata in tutto il documento, come richiesto dal master plan:

- **[VERIFICATO]** — dato raccolto ora con un comando reale e visibile in questo documento.
- **[STORICO]** — valore dichiarato dal master plan o dalla configurazione esistente, non riconfermato.
- **[IPOTESI]** — inferenza ragionevole non direttamente dimostrata.
- **[NON VERIFICABILE]** — accesso non disponibile.

---

## 1. Host locale (dove opera Pi Agent)

### 1.1 Identità reale della macchina

| Voce | Valore | Stato |
|---|---|---|
| Modello | **Raspberry Pi 3 Model B Rev 1.2** (`/proc/device-tree/model`) | [VERIFICATO] |
| OS | Debian GNU/Linux 13 (trixie), Debian 13.7 | [VERIFICATO] |
| Kernel | `6.18.50+rpt-rpi-v8`, aarch64 | [VERIFICATO] |
| CPU | 4 × ARM Cortex-A53 @ 1200 MHz (min 600) | [VERIFICATO] |
| RAM totale | **905 MiB** | [VERIFICATO] |
| RAM disponibile al momento dell'audit | **394 MiB** | [VERIFICATO] |
| Swap | 2.9 GiB (182 MiB usati) | [VERIFICATO] |
| Disco root | `/dev/mmcblk0p2` 29 GB, 19 GB usati, **8.2 GB liberi (70%)** | [VERIFICATO] |
| `/boot/firmware` | 505 MB, 439 MB liberi | [VERIFICATO] |
| Temperatura SoC | 41.9–42.4 °C | [VERIFICATO] (`vcgencmd measure_temp`) |
| Acceleratori NPU | **Assenti** (`/dev/npu*` non presenti; `/dev/dri` card0 = VideoCore VII/V3D, non utilizzabile per inference LLM in modo utile) | [VERIFICATO] |
| Sudo senza password | **Non disponibile** (`sudo: a password is required`) | [VERIFICATO] |

> **DISCREPANZA MAGGIORE vs MASTER PLAN.** Il piano descrive il coordinatore come **GMKtec EVO-X2 Pro, 68 GB RAM**. La macchina su cui gira attualmente Pi Agent ed in cui si trova `/home/marco/KOVARA/masterplan.md` è un **Raspberry Pi 3 con 1 GB di RAM**. Questo cambia radicalmente i vincoli di implementazione (nessun componente pesante, nessun indicizzatore embedding locale, nessun modello locale su questo host).

### 1.2 Pi Agent

| Voce | Valore | Stato |
|---|---|---|
| Percorso binario | `/home/marco/.pi/agent/bin/pi` | [VERIFICATO] |
| Versione | **1.5.2** (`pi --version`) | [VERIFICATO] |
| Provider di default | `strata` | [VERIFICATO] (`settings.json`) |
| Modello di default | `qwen3.8-flash-next-iq3_xxs` | [VERIFICATO] |
| Provider `strata` → baseUrl | `http://192.168.1.22:8080/v1`, api `openai-completions` | [VERIFICATO] |
| Provider `jetson` → baseUrl | `http://192.168.1.24:8080/v1`, api `openai-completions` | [VERIFICATO] |
| Modeli dichiarati nel provider `jetson` | `Spark-X2.6-4B-Q4_K_M.gguf` (ctx 65536), `qwen3.8-4b-distill` (ctx 16384), `LFM2.5-8B-A1B-UD-Q3_K_M.gguf` (ctx 32768) | [VERIFICATO come configurazione] |
| Chiavi API | presenti nei file di configurazione (valori **non riportati** in questo documento) | [VERIFICATO che esistono] |
| Package Pi attivi | `npm:pi-agent-extensions`, `npm:pi-subagents` (v. 0.90.0) | [VERIFICATO] |
| Estensioni locali | `~/.pi/agent/extensions/plan-mode` | [VERIFICATO] |
| Definizioni agente | `~/.pi/agent/agents/lfm.md` | [VERIFICATO] |
| Compaction | abilitata, reserveTokens/maxRecentTokens attivi | [VERIFICATO] |

Le chiavi API e i valori `maxTokens` sono stati letti solo come presenza e **redatti**.

### 1.3 Servizi attivi su questo host

Servizi in stato `running` [VERIFICATO]: `myllmwiki-rag`, `ssh`, `smbd`, `nmbd`, `winbind`, `vsftpd`, `avahi-daemon`, `NetworkManager`, `cron`, `dbus`, `polkit`, `udisks2`, `systemd-timesyncd`, `vncserver-x11-serviced`, `rpcbind`, `nfs-blkmap`, `bluetooth`, `wpa_supplicant`, `getty@tty1`, `user@1000`, `systemd-journald/logind/udevd`.

Porti in ascolto [VERIFICATO con `ss -ltnp`]:

| Porta | Servizio | Nota |
|---|---|---|
| 21 | vsftpd | già esposto sulla LAN |
| 22 | ssh | |
| 111 / 139 / 445 | rpcbind, Samba | già esposto sulla LAN |
| 5900 | VNC | già esposto sulla LAN |
| **8090** | `uvicorn rag_service:app --host 0.0.0.0` (myLLMWiki RAG, FastAPI) | servizio attivo da 12 giorni |

**Nessuna porta libera e assegnabile senza verificare le convenzioni esistenti**: le porte 8080 e 8081 su questo host sono libere, ma sono già occupate da LFM2.5 e Nomic sulla Jetson; la pianificazione deve evitare ambiguità (vedi §7).

Consumo RAM dei processi principali [VERIFICATO]: `pi` ≈ 195 MiB, `uvicorn` (RAG) ≈ 157 MiB, Samba ≈ 60 MiB. Totale usato ≈ 511 MiB su 905 MiB.

### 1.4 Unità systemd esistente rilevante

`/etc/systemd/system/myllmwiki-rag.service` [VERIFICATO]: `User=marco`, `WorkingDirectory=/home/marco/myLLMWiki`, esegue `/home/marco/myvenv3119/bin/uvicorn rag_service:app --host 0.0.0.0 --port 8090`, `Restart=on-failure`.

⚠️ **Rischio sicurezza rilevato:** l'unità contiene una `Environment=RAG_API_KEY=...` **in chiaro** all'interno del file di unità [VERIFICATO; valore redatto, non riportato]. Non è un file `.env`, ma è comunque un segreto leggibile. Operazione proposta §8.

### 1.5 Linguaggi, strumenti, dipendenze

| Voce | Valore | Stato |
|---|---|---|
| Python | 3.11.9 | [VERIFICATO] |
| pip | 24.0 | [VERIFICATO] |
| Node | v24.21.0 | [VERIFICATO] |
| npm | 11.19.0 | [VERIFICATO] |
| git | 2.47.3 | [VERIFICATO] |
| `llama.cpp` / `llama-server` su questo host | **Assenti** (`which llama-server llama-cli` vuoto) | [VERIFICATO] |
| venv esistenti | `~/myvenv3119` (Python 3.11), `~/myvenv3810`, `~/myvenvtest` | [VERIFICATO] |
| `~/myvenv3119` contiene | fastapi 0.141.1, uvicorn 0.53.0, pydantic 2.13.5, pydantic-settings, httpx 0.28.1, websockets 17.1, websocket-client, aiosqlite 0.22.1, numpy 2.4.6 | [VERIFICATO] |
| `~/myvenvtest` contiene | Django 5.2.17, django-mathfilters, httpx, psutil 7.2.2, pydantic | [VERIFICATO] |
| `psutil` in `myvenv3119` | **assente** | [VERIFICATO] |
| `pytest` (venv e globale) | **assente** | [VERIFICATO] |
| Python di sistema (deap) | nessun fastapi/uvicorn/psutil | [VERIFICATO] |
| Accesso a PyPI | `https://pypi.org/simple/psutil/` → HTTP 200 | [VERIFICATO] |
| Accesso a Hugging Face | HTTP 200 | [VERIFICATO] |
| Progetto RAG esistente | `/home/marco/myLLMWiki` con `rag_service.py`, `hybrid_retrieval.py`, indice BM25 (3468 chunk), storage | [VERIFICATO] |

`/home/marco/KOVARA` prima di questo audit conteneva solo `masterplan.md` ed era **fuori da un repository git** [VERIFICATO].

---

## 2. Jetson Orin Nano Super — 192.168.1.24

### 2.1 Accesso disponibile

| Canale | Esito | Stato |
|---|---|---|
| ICMP | risponde, RTT ≈ 0.5 ms | [VERIFICATO] |
| Porta 22 | aperta, ma `ssh jetson@192.168.1.24` → `Permission denied (publickey,password)` | [VERIFICATO] |
| HTTP 8080 | aperta | [VERIFICATO] |
| HTTP 8081 | aperta | [VERIFICATO] |
| Porta 11434 (Ollama) | chiusa | [VERIFICATO] |

**Conseguenza:** OS, kernel, versione CUDA, temperatura, RAM libera, servizi systemd interni, percorsi e versioni di llama.cpp sulla Jetson **non sono verificabili** da questo host senza credenziali. Sono tutti **[NON VERIFICABILE]** in questo momento.

> **AGGIORNAMENTO (secondo passaggio dello stesso giorno):** dopo autorizzazione
> dell'utente la chiave pubblica del coordinatore è stata aggiunta in
> `authorized_keys` sulla Jetson. L'accesso SSH ora funziona **a chiave**, senza
> password. I dati del §2.6 sostituiscono i campi «non verificabile».

### 2.2 Servizi LLM (dedotti dal piano di rete, CONFERMATI via HTTP)

**Porta 8080 — llama.cpp server [VERIFICATO via HTTP]:**
- `/health` → `{"status":"ok"}`
- `/v1/models` → un solo modello caricato:
  `/home/jetson/ai/models/lfm2.5-8b-a1b/LFM2.5-8B-A1B-UD-Q3_K_M.gguf`
- `/props` → `n_ctx = 32768`, `n_vocab = 128000`, formato gguf
- fingerprint build: `b12010-d63fbfe79`
- Il percorso del modello **corrisponde esattamente** a quello dichiarato [STORICO] nel master plan §3.2 → riconfermato.

**Porta 8081 — servizio embeddings Nomic [VERIFICATO via HTTP]:**
- `/health` → `{"status":"ok"}`
- `/v1/models` → `/home/jetson/ai/models/embeddings/nomic-embed-text-v1.5.Q4_K_M.gguf`
- `POST /embedding {"input":"prova di embedding"}` → vettore denso restituito effettivamente
- `/` → HTTP 415 (endpoint embeddings puro, non OpenAI-completions) [VERIFICATO]

**Nomic è quindi attivo e funzionante oggi. Non è stato toccato.**

### 2.3 Benchmark baseline reale su LFM2.5-8B-A1B-UD-Q3_K_M [VERIFICATO]

Richieste eseguite tramite `/completion` (llama.cpp nativo), context cache attiva:

| Richiesta | prompt_ms | prompt tok/s | gen tok/s | TTFT |
|---|---|---|---|---|
| `n_predict=128` | 209 ms | 66.9 | **23.6** | ≈0.21 s |
| `n_predict=256` (cache parziale) | 76 ms | 52.5 | **23.6** | ≈0.21 s |

Baseline ufficiale da usare come riferimento per i benchmark futuri: **~23.6 token/s in generazione, ~67 token/s in prompt-processing, TTFT ~0.2 s, context 32768.**

### 2.4 Risultato critico: tool calling NON operativo

Test eseguito: `POST /v1/chat/completions` con `tools=[get_weather(città)]` su LFM2.5.

Risultato [VERIFICATO]:
- `message.tool_calls` → **None**
- `message.content` → stringa vuota
- `message.reasoning_content` → testo in cui il modello *narra* di voler usare il tool, senza emettere alcuna chiamata strutturata

**Conclusione operativa: il tool calling sulla Jetson oggi non è funzionante.** Il modello corrente è un modello reasoning e llama-server non produce chiamate strutturate con questa configurazione. Il requisito critico del master plan §6.1 punto 1-7 va verificato nuovamente per ogni modello candidato (MiniCPM5-2B incluso). Non va dichiarato operativo.

### 2.5 Risultato critico: il routing multi-modello oggi non esiste

Test eseguito: richiesta a `/v1/chat/completions` con `"model":"Spark-X2.6-4B-Q4_K_M.gguf"` [VERIFICATO].

Risultato: il server **risponde comunque con LFM2.5** (`"model":"/home/jetson/ai/models/lfm2.5-8b-a1b/..."`). llama-server serve solo il modello caricato e accetta qualsiasi id senza errore.

**Conseguenze:**
1. I modelli `Spark-X2.6-4B-Q4_K_M.gguf` e `qwen3.8-4b-distill` dichiarati nel provider `jetson` di Pi **non sono oggi serviti** (possiamo solo dire che non sono caricati sul server 8080; se i file GGUF esistano su disco è **[NON VERIFICABILE]**).
2. Senza un Model Manager (es. llama-swap o equivalente) un Router KOVARA che scelga "l'esperto sbagliato" ottiene silenziosamente una risposta dall'esperto sbagliato, senza errore. Questo è un rischio di correttezza, non solo di performance.
3. La strategia STAGED del master plan §6 e il Model Manager §7 sono therefore indispensabili, non opzionali.

---

### 2.6 Audit interno completato (accesso SSH autorizzato) [VERIFICATO]

**Sistema:** Ubuntu 22.04.5 LTS, kernel `5.15.185-tegra`, aarch64, hostname `ubuntu`.
**CPU:** 6 core ARM Cortex-A78AE (2 cluster da 3). **RAM totale:** 7,4 GiB.
**Stato misurato:** 5,6 GiB usati, **1,6 GiB disponibili**, swap zram 3,7 GiB (293 MiB usati).
**Disco:** `/dev/nvme0n1p1` 233 GB, 96 GB usati, **126 GB liberi**.
**Temperature:** 42,7-44,7 °C (thermal_zone leggibili).
**Modalità NVPower:** `15W` (dato decisivo per la velocità osservata).
`nvidia-smi` presente: GPU `Orin (nvgpu)`, senza contatori di memoria disponibili.

**llama.cpp:** `/home/jetson/ai/llama.cpp/build/bin/llama-server`,
versione **0.8.0-dev, build 12010, commit d63fbfe79**, build **CUDA**
(`libggml-cuda.so.0.28.0` presente), costruita il 30/10.

**Servizi systemd (stato reale):**

| Unità | Stato | Dettaglio |
|---|---|---|
| `lfm25.service` | **active running** (pid 33517) | llama-server su 0.0.0.0:8080, `--n-gpu-layers 99`, **`--ctx-size 32768`**, `--batch-size 512`, `--cache-type-k/v q4_0`, `--flash-attn on`, **`--jinja`**, `--temp 0.2`, `--timeout 600`, `Restart=on-failure` |
| `llama-embed.service` | **active running** (pid 766) | nomic-embed su 0.0.0.0:8081, `--embedding`, `--ctx-size 4096`, `--batch-size 4096` |
| `llama-gemma.service` | disabled | llama-server con Gemma 4, non in esecuzione |
| `ollama.service` | disabled | ollama, non in esecuzione |

**Impronta RAM reale dei processi (RSS):** llama-server LFM2.5 = **4,97 GB**;
llama-server Nomic = **480 MB**. Somma ≈ 5,45 GB su 7,4 GiB totali: **non c'è
spazio per un secondo modello generativo insieme a LFM2.5**.

**Modelli GGUF realmente presenti** (`/home/jetson/ai/models/`):

| Cartella | File | Dimensione |
|---|---|---|
| `embeddings/` | nomic-embed-text-v1.5.Q4_K_M.gguf | 84 MB |
| `lfm2.5-8b-a1b/` | LFM2.5-8B-A1B-UD-Q3_K_M.gguf | 3,94 GB |
| `lfm3-1.7b/` | LFM3-1.7B-Q4_K_M.gguf | 1,10 GB |
| `qwen2.5-coder-7b/` | qwen2.5-coder-7b-instruct-q4_k_m.gguf | 4,68 GB |
| `qwen3.8-4b-distill/` | Qwen3.8-4B-Q4_K_M.gguf | 2,78 GB |
| `spark/` | Spark-X2.5-4B-Q4_K_M.gguf / Spark-X2.6-4B-Q4_K_M.gguf | 2,60 / 3,54 GB |
| `gemma-4/` | gemma-4-E2B-it-Q4_K_M / gemma-4-E4B-it_Q4_K_M | 3,11 / 5,34 GB |
| `qwen3.5-4b/`, `qwen3.5-9b/`, `qwen3.8-9b/` | presenti (inventario completo in `docs/MODELS.md`) | — |

**Conseguenze operative:**
1. La Jetson possiede già modelli adatti al ruolo Coder (qwen2.5-coder-7b, Spark,
   Qwen3.8-4B-distill, LFM3-1.7B): la scelta del candidato non deve essere presa
   «a priori» ma in base a RAM disponibile e tool calling verificato.
2. Con LFM2.5 caricato restano 1,6 GB liberi: **nessun secondo modello generativo
   può coesistere**. Servire un esperto alternativo richiede swap (arresto
   controllato di `lfm25.service`, mai di `llama-embed.service`).
3. Il flag `--jinja` è già attivo: llama.cpp usa il chat template del modello.
   Il tool calling dipende quindi dal template e dal parser del modello servito,
   non da una mancanza di configurazione del server.

### 2.7 Download Coder eseguito (autorizzato)

`/home/jetson/ai/models/minicpm5-2b/MiniCPM5-2B-Q4_K_M.gguf`,
1.561.318.368 byte (corrispondenti all'atteso),
sha256 `ec2d5801640099e97d8d7e8003ad4d81f336e757811f03a26173dddf386602fd`.
Nessun servizio avviato, fermato o modificato. Nessun file esistente sovrascritto.

### 2.8 Tool calling: secondo test, risultato contrario [VERIFICATO]

Dopo l'installazione di llama-swap lo stesso llama-server (build 12010, `--jinja`)
è stato provato con un modello diverso, caricato on-demand:

| Campo | Valore reale |
|---|---|
| modello richiesto | `test-lfm3-1.7b` (LFM3-1.7B-Q4_K_M.gguf) |
| `finish_reason` | **`tool_calls`** |
| `tool_calls` | `[{"type":"function","function":{"name":"get_weather","arguments":"{\"citta\":\"Roma\"}"}}]` |
| usage | prompt 94, completion 83 token |

Quindi **la capacità di tool calling esiste nel server**: il limite rilevato su
LFM2.5-8B-A1B (§2.4) è del modello/template, non dell'infrastruttura. Implicazione
per KOVARA: il probe di un esperto deve verificare anche il tool calling con una
sonda reale, non solo `/health` e `/models`.

### 2.9 llama-swap installato sulla Jetson [VERIFICATO]

- Binario `/home/jetson/ai/llama-swap/llama-swap`, versione **v275 (e0274d5)**,
  asset `llama-swap_275_linux_arm64.tar.gz` (repo `mostlygeek/llama-swap`).
- Ascolta su `0.0.0.0:8085`; gli llama-server che genera ascoltano solo su
  `127.0.0.1` con porta dinamica (osservata: 5801).
- Config `/home/jetson/ai/llama-swap/swap.yaml` (origine versionata:
  `config/jetson/swap.yaml`).
- Caricamento on-demand reale: richiesta a `test-lfm3-1.7b` completata in **7,5 s**
  complessivi (caricamento compreso); campo `model` della risposta:
  `/home/jetson/ai/models/lfm3-1.7b/LFM3-1.7B-Q4_K_M.gguf`.
- API di controllo verificate: `GET /running`, `POST /api/models/unload` → `{"msg":"ok"}`.
- Dopo l'unload: nessun modello caricato da llama-swap; `lfm25.service` (pid 33517)
  e `llama-embed.service` (pid 766, Nomic) **mai interrotti**.

### 2.10 RAM misurata durante uno swap (vincolo progettuale)

| Momento | Available RAM |
|---|---|
| prima del caricamento on-demand | **1655 MB** |
| con LFM3-1.7B caricato (ctx 4096, `--n-gpu-layers 99`) | **264-334 MB** |
| dopo unload | **971 MB** (non ritorna a 1655: cache e swap residuo) |
| swap usato | da 293 MB a **799 MB** su zram 3,8 GB |

Conseguenza: con `lfm25.service` attivo (RSS 4,37-4,97 GB) **non c'è spazio per
MiniCPM5-2B** (~2 GB fra pesi e cache). Servire il Coder richiede di liberare
LFM2.5, cioè migrare il General dentro llama-swap fermando `lfm25.service`:
operazione **non autorizzata e non eseguita**.

### 2.11 Provider Pi Agent dichiarati (verificato in `~/.pi/agent/models.json`)

| Provider | baseUrl | Modelli dichiarati |
|---|---|---|
| `strata` (default) | `http://192.168.1.22:8080/v1` | `qwen3.8-flash-next-iq3_xxs` |
| `jetson` | `http://192.168.1.24:8080/v1` | `Spark-X2.6-4B-Q4_K_M.gguf`, `qwen3.8-4b-distill`, `LFM2.5-8B-A1B-UD-Q3_K_M.gguf` |

I primi due id non sono serviti dal llama-server attuale (carica solo LFM2.5) —
vedi §2.5. Sono però gli id che llama-swap renderebbe realmente raggiungibili,
perché i file esistono già su disco.

## 3. Host 192.168.1.22 — Strata

| Voce | Esito | Stato |
|---|---|---|
| ICMP | risponde (RTT osservato 60–257 ms, anomalo per una LAN; possibile busy/latenza di scheduling) | [VERIFICATO] |
| ARP | `08:f9:7e:ee:32:45` REACHABLE | [VERIFICATO] |
| Porta 8080 | aperta | [VERIFICATO] |
| `GET /` | HTML `<title>Strata</title>` con `web/tokens.css` | [VERIFICATO] |
| `GET /v1/models` | **HTTP 401** (autenticazione richiesta) | [VERIFICATO] |
| Porta 22 | aperta, `ssh marco@192.168.1.22` → `Permission denied (publickey,password)` | [VERIFICATO] |
| Porte 8081, 11434 | chiuse | [VERIFICATO] |

**Strata è attivo e raggiunge il provider Pi configurato** (la sessione attuale di Pi sta effettivamente usando `qwen3.8-flash-next-iq3_xxs`). Hardware, OS, RAM, modello servito, quantizzazione e contesto di Strata sono **[NON VERIFICABILE]** senza credenziali.

**[IPOTESI]**: 192.168.1.22 è il GMKtec EVO-X2 Pro del master plan (coordinatore + Strata). Non dimostrabile dall'audit attuale.

---

## 4. Confronto con il master plan

| Assunzione del piano | Realtà verificata | Esito |
|---|---|---|
| Coordinatore = GMKtec EVO-X2 Pro, 68 GB RAM | Host operativo attuale = **Raspberry Pi 3, 1 GB RAM** | ❌ non confermato / da chiarire |
| Jetson IP 192.168.1.24 | ✅ risponde | ✔ confermato |
| llama.cpp su Jetson, percorso `/home/jetson/ai/...` | percorsi modello confermati via HTTP; eseguibile e build non verificabili | ⚠️ parzialmente confermato |
| LFM2.5-8B-A1B porta 8080 | ✅ attivo | ✔ confermato |
| Nomic porta 8081 | ✅ attivo e funzionante | ✔ confermato |
| Contesto 32K su LFM2.5 ("da verificare") | ✅ `n_ctx = 32768` | ✔ confermato |
| Provider Pi `strata` / endpoint | ✅ esistente e funzionante | ✔ confermato |
| Tool calling utilizzabile dagli esperti | ❌ non prodotto dal server attuale | ✗ da risolvere |
| Più esperti selezionabili via id modello | ❌ il server jetson ignora l'id | ✗ da risolvere |
| RAM Jetson critica (<1 GB libero in passato) | non misurabile ora | ⚠️ non verificabile |
| Pi Agent 1.5.2 | ✅ 1.5.2 | ✔ confermato |
| `pytest` come framework di test | assente ma PyPI raggiungibile | ✔ installabile (autorizzato) |
| Dashboard Django | Django 5.2.17 già disponibile in `~/myvenvtest` | ✔ |
| FastAPI Core | fastapi+uvicorn+aiosqlite già disponibili in `~/myvenv3119` | ✔ |
| `psutil` per Resource Monitor | presente in `~/myvenvtest`, assente in `myvenv3119` | ✔ installabile |

---

## 5. Problemi individuati

1. **P1 — Host errato / non dichiarato.** Il piano presuppone 68 GB di RAM sul coordinatore. L'host reale ha 905 MiB, di cui 394 MiB liberi. Componenti pesanti (indicizzazione embedding locale, dashboard Django con WebSocket, benchmark) **non possono essere caricati tutti insieme** su questo host.
2. **P1 — Nessun tool calling utilizzabile oggi.** Nessun esperto KOVARA può eseguire strumenti in modo strutturato sulla Jetson attuale.
3. **P1 — Nessun meccanismo di selezione modello.** llama-server accetta id arbitrari servendo comunque LFM2.5: un Router che non verifica l'id realmente servito produce risultati attribuiti all'esperto sbagliato.
4. **P2 — Nessuna credenziale SSH** verso 192.168.1.22 e 192.168.1.24: l'audit hardware/software interno di entrambe le macchine è bloccato.
5. **P2 — `sudo` richiede password** su questo host: le unità systemd KOVARA non possono essere create senza intervento umano.
6. **P2 — Segreto in chiaro** in `myllmwiki-rag.service` (`RAG_API_KEY`, valore redatto).
7. **P2 — Disco in esaurimento:** 8.2 GB liberi. Un modello GGUF Q4_K_M da 2–4 GB + venv + log + backup li consumerebbe in gran parte. I download di modelli vanno dimensionati prima di essere autorizzati.
8. **P3 — Porte 21/139/445/5900 già esposte** su questo host: il requisito "LAN privata, nessuna esposizione Internet" è rispettato verso Internet, ma la superficie LAN interna è ampia. Non è compito di KOVARA modificarlo senza autorizzazione.
9. **P3 — Vincolo di un solo modello generativo sulla Jetson** non ancora enforcement: oggi enforced solo dal fatto che un solo llama-server è in esecuzione.

## 6. Rischio principale da proteggere

- **Nomic su 8081**: attivo, usato come servizio di embedding. Ogni operazione di swap/ricarica modelli deve escludere la porta 8081.
- **Provider `strata` e `settings.json` di Pi**: non modificare.
- **myllmwiki-rag su 8090**: servizio attivo e dipendente da `~/myvenv3119`; KOVARA **non deve riusare quel venv** per evitare di alterare un servizio in produzione.

---

## 7. Architettura di installazione proposta (adattata alla realtà)

Derivata dai dati sopra, non dal piano ideale.

1. **KOVARA Core su questo host (`/home/marco/KOVARA`)** con venv dedicato `~/KOVARA/.venv` (non condivide `myvenv3119`). FastAPI + aiosqlite + asyncio, uvicorn su **porta 8082** (8080/8081 sono già occupate dai servizi Jetson; 8090 è occupato dal RAG; 8082 risulta libera su questo host [VERIFICATO]).
2. **Nessun modello locale su questo host.** Tutti gli esperti restano sulla Jetson.
3. **Model Manager lato Jetson**: richiesta di accesso SSH autorizzato come prerequisito. Fino a quell'accesso, KOVARA può solo (a) verificare `/v1/models` e `/health` e (b) **rifiutare** task il cui esperto non è realmente caricato — comportamento conservativo, non silenzioso.
4. **Router con verifica post-risposta**: ogni risposta include il campo `model` restituito dal server; se non corrisponde all'esperto richiesto il task viene marcato `failed` (non completato). Questo mitiga P1-3 finché non esiste un vero swap.
5. **Smart Queue SQLite** con WAL, stato `queued/running/completed/failed/interrupted`, ripresa al riavvio, idempotenza per `task_id`.
6. **Memory Manager**: riuso del servizio Nomic esistente via HTTP (nessun caricamento locale di modelli embedding) + FTS5 SQLite locale.
7. **Resource Monitor** con `psutil` (RAM/host) e sondaggi HTTP verso i server per lo stato servizi.
8. **Dashboard** rinviata: su 1 GB di RAM Django+uvicorn+RAG+Pi insieme sono a rischio. Proposta: Fase 1 Foundation, poi Core headless; Dashboard valutata dopo la decisione sull'host definitivo.
9. **Unità systemd**: da creare solo con autorizzazione esplicita (sudo con password).

## 8. Operazioni che richiedono autorizzazione esplicita

1. Credenziali/chiave SSH per `192.168.1.24` (Jetson) e, se serve, `192.168.1.22` (Strata) — necessarie per completare l'audit e per qualsiasi gestione modelli.
2. Creazione di unità systemd KOVARA (richiede `sudo` con password).
3. Download di qualsiasi modello GGUF sulla Jetson (MiniCPM5-2B, MiniCPM-V-4.7, MiniCPM-OCR) e relativa quantizzazione.
4. Avvio/arresto o modifica di `llama-server` 8080 sulla Jetson, e qualsiasi operazione che possa toccare Nomic 8081.
5. Modifica del file `myllmwiki-rag.service` per rimuovere la chiave in chiaro.
6. Installazione di `pytest`, `psutil` e altre dipendenze (proposta: in `~/KOVARA/.venv` dedicato).
7. Decisione sull'host definitivo del Core (Raspberry Pi 3 attuale vs GMKtec EVO-X2 Pro da 68 GB).

## 9. Elementi non verificabili (e cosa è cambiato)

Verificati nel secondo passaggio (vedi §2.6): OS/kernel Jetson, CPU, RAM totale e
disponibile, zram, disco, temperature, NVPower mode, versione llama.cpp e build
CUDA, servizi systemd e loro parametri di avvio, RSS dei processi modello,
inventario modelli GGUF.

Restano non verificabili senza ulteriori accessi:

- Hardware/OS/RAM/modelli serviti da Strata (192.168.1.22): la chiave SSH del
  coordinatore non è autorizzata su quell'host.
- Consumo energetico reale (nessun misuratore disponibile sul percorso).
- Presenza di un servizio di monitoraggio Jetson (Jetson Stats) esportabile.
- Licenze dei modelli GGUF già presenti sulla Jetson (non verificate una per una).

---

**Conclusione della Fase Zero.** L'audit è eseguito e completo per l'host locale e per i servizi HTTP. Le due macchine remote sono raggiungibili solo via HTTP: i loro sistemi interni restano non auditati. Il master plan non può essere eseguito così com'è scritto: le assunzioni su hardware del coordinatore, su tool calling e su selezione modello risultano **smentite** dai dati raccolti. Prima di installare qualsiasi componente è necessaria una decisione sull'host e l'autorizzazione per l'accesso SSH alla Jetson.
