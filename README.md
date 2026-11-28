<p align="center">
  <img src="assets/clips/clip-il-faro-web.gif" alt="Clip KOVARA: un faro che si accende, il fascio, la lanterna con il core, il prisma che divide la luce in tante luci" width="300">
  <img src="assets/clips/clip-uomo-bicicletta-web.gif" alt="Clip KOVARA: un uomo in bicicletta su una strada alberata, controluce, al tramonto" width="300">
  <img src="assets/clips/clip-le-carte-web.gif" alt="Clip KOVARA: una parete di schedine d'archivio, una schedina luminosa estratta, un filo di luce fra due gruppi" width="300">
  <img src="assets/clips/clip-sei-fili-web.gif" alt="Clip KOVARA: una lampada sopra un piccolo core, tre punti di luce su un cavo, barattoli colorati accesi, un relais" width="300">
</p>

<h1 align="center">KOVARA</h1>

<p align="center">
  <b>Un core. Tante menti.</b><br>
  Orchestratore di esperti LLM locali: Pi Agent + un Core FastAPI su Raspberry Pi da 949 MB + una Jetson Orin Nano con llama-swap, Nomic embeddings e stable-diffusion.cpp. Tutto in LAN.<br>
</p>

<p align="center">
  <img src="assets/img/badge-lan.svg" alt="100% LAN">
  <img src="assets/img/badge-zero-cloud.svg" alt="zero cloud">
  <img src="assets/img/badge-no-keys.svg" alt="no provider keys">
  <img src="assets/img/badge-137tests.svg" alt="137 pytest">
  <img src="assets/img/badge-measured.svg" alt="numbers measured">
  <img src="assets/img/badge-v1.svg" alt="v1.0.0">
</p>

<p align="center">
  <a href="#italiano">Italiano</a> ·
  <a href="#english">English</a> ·
  <a href="#limiti">Limiti dichiarati</a> ·
  <a href="#replica">Come replicarlo</a>
</p>

---

# Italiano

## Cos'è

KOVARA è un **orchestratore di esperti LLM locali**. Un solo processo FastAPI su un Raspberry Pi
da 949 MB smista i task a modelli piccoli serviti su una NVIDIA Jetson Orin Nano (8 GB) tramite
`llama-swap`: testo, codice, visione, OCR, embeddings e **generazione di immagini**.

Nessuna API di cloud. Nessuna chiave di provider. Nessun dato che esce di casa.
TLS autoprodotto, ascolto solo sulla LAN.

**Anche il modello che coordina è locale**: Pi Agent usa `qwen3.8-flash-next-iq3_xxs`, servito dal
servizio **Strata** su un GMKtec EVO-X2 Pro da 64 GB (`192.168.1.22:8080`), contesto 204.800 token.

La parte interessante non è "un LLM in casa": è che **un modello alla volta** viene scelto,
caricato, verificato e misurato — e quando qualcosa non torna il task **fallisce in modo
dichiarato** invece di rispondere con il modello sbagliato.

## Le clip: generate da KOVARA, montate a casa

KOVARA non ha un esperto video. L'esperto `image` genera i singoli fotogrammi; `build/make_clips.py`
li monta con movimenti Ken Burns e dissolvenze incrociate. Solo Pillow: niente ffmpeg, niente rete.
Dal 28-11-2026 l'esperto `image` usa **FLUX.2 [klein] 4B Q4_0** attraverso lo shim one-shot su
`:8084` (stable-diffusion.cpp SD1.5 su `:8083` resta attivo come fallback).

| Clip | Keyframe | Misura |
|---|---|---|
| «La board al lavoro» | 7 (512×512, FLUX.2) | 83 frame, 10,0 s, 71-75 s per frame generato sulla Jetson |
| «Il faro e le tante luci» | 7 (512×512, 768×432) | 88 frame, 10,6 s, 29-45 s per frame generato sulla Jetson |
| «L'uomo in bicicletta» | 6 (512×512) | 90 frame, 9,9 s |
| «Le carte della memoria» | 5 (512×512) | 74 frame, 8,9 s, 29-34 s per frame |
| «Il tavolo dei sei fili» | 5 (512×512) | 75 frame, 9,0 s, 29-32 s per frame |

Dei 16 keyframe generati con SD1.5 per le due clip del 27-11, 10 sono stati usati e 6 scartati.
Dei 9 keyframe FLUX.2 del 28-11, 7 sono stati usati e 2 rigenerati con lo stesso seed e il prompt
corretto. Ognuno viene misurato da `build/optimize_frames.py` (mediana di luminanza, neri chiusi,
bianchi bruciati, distanza dal frame precedente) e schiarito solo se sta sotto soglia; le copie
schiarite finiscono in `build/qc/` e vengono date da leggere all'esperto web (MiniCPM-V) prima del
montaggio.

Prompt, seed, passi, CFG, tempi e `sha256` di ogni immagine sono in
[`build/prompts.md`](build/prompts.md): le clip si rigenerano da zero.

## Architettura

```text
  Pi Agent 1.6.1 (portatile, 1,9 GiB)          Browser LAN
        |  kovara-extension, 6 strumenti           |  HTTPS + WSS
        v                                          v
  KOVARA Core -- FastAPI :8082, TLS autoprodotto, SQLite WAL, un processo
  |-- Router SMART  --> ModelManager (gate) --> ResourceMonitor
  |-- SmartQueue (asyncio + SQLite, 1 worker per host)
  |-- EventBus  --> DashboardHub (WS live, auth nel primo frame)
  |-- MetricsCollector (1 campione / 10 s, retention 24 h)
  '-- ExpertClient --v http://192.168.1.24:8080  llama-swap v275  (8 profili GGUF)
                     +-> http://192.168.1.24:8081  Nomic embed v1.5 (protetto)
                     +-> http://192.168.1.24:8084  flux shim (FLUX.2 klein 4B, one-shot)
                     '--> http://192.168.1.24:8083  sd-server SD1.5 (fallback)

  La mente del coordinatore, sulla stessa LAN:
  http://192.168.1.22:8080/v1  -- GMKtec EVO-X2 Pro, 64 GB, servizio Strata
      qwen3.8-flash-next-iq3_xxs -- contesto 204.800 token -- input immagini
```

| Nodo | Ruolo | Realtà misurata |
|---|---|---|
| GMKtec EVO-X2 Pro — 192.168.1.22 | Cervello del coordinatore | 64 GB RAM (68 GB nel master plan), servizio Strata su `:8080`, `qwen3.8-flash-next-iq3_xxs`, contesto 204.800, `"loaded": true` |
| Portatile `marco-K50IJ` — 192.168.1.23 | Agente (Pi Agent 1.6.1 + kovara-extension) | 1,9 GiB RAM, 6 strumenti `kovara_*`, esegue le tool call |
| Raspberry Pi `marco-raspPy` — 192.168.1.16 | Core, coda, router, dashboard | 949 MB RAM totali, processo Core ~65 MB RSS, `systemd` active + enabled |
| Jetson Orin Nano — 192.168.1.24 | Gli esperti | Ubuntu 22.04.5, L4T R36.5.0, aarch64, 7,4 GiB RAM, 10-12 W di picco, 53,7-55,7 °C |

Dettaglio completo: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Il livello Pi Agent

KOVARA non è un agente: è il livello **sotto** l'agente. Le decisioni le prende **Pi Agent 1.6.1**,
che gira sul portatile e parla con l'estensione `kovara-extension`:

| Strumento | Cosa fa |
|---|---|
| `kovara_health_check` | stato del Core e risorse del nodo |
| `kovara_model_status` | servizio raggiungibile, modello caricato, corrispondenza |
| `kovara_select_expert` | quale esperto sceglierebbe il Router, e perché |
| `kovara_run_task` | coda + esperti; per `kind=image` scrive PNG sul disco del Core |
| `kovara_memory_search` | ricerca ibrida FTS5 (BM25) + vettori Nomic, `mode` dichiarato |
| `kovara_memory_store` | indicizza un documento come nuova versione |

Trasporto reale: HTTPS con il certificato LAN come CA (`KOVARA_TLS_CA_FILE`) e chiave di sessione
letta da file con permessi **0600** — con 0644 l'estensione la rifiuta e le chiamate restano 401.

Il modello del coordinatore è servito da Strata (`api: openai-completions`) ed è un GGUF locale:
`qwen3.8-flash-next-iq3_xxs`, contesto 204.800 token, input immagini, costo 0 perché non c'è
nessun provider da pagare. Gli esperti KOVARA restano **strumenti subordinati**: testo in ingresso,
testo (o PNG) in uscita, mai shell e mai file.

## Gli esperti

| Esperto | Profilo llama-swap | Modello | Cosa è stato verificato |
|---|---|---|---|
| General + Coder | `coder-minicpm5-2b` (preload) | MiniCPM5-2B Q4_K_M, ctx 8192 | tool calling nativo **5 prove su 5** con strumenti realmente eseguiti; 18,6 tok/s; TTFT minimo 0,08 s |
| Tools (alternativo) | `tools-lfm3-1.7b` | LFM3-1.7B Q4_K_M | 5 prove su 5; 26,0 tok/s, prompt 604 tok/s |
| General (alternativo) | `general-lfm25` | LFM2.5-8B-A1B Q3_K_M, ctx 32768 | 23,5 tok/s, **tool calling 1 prova su 5** |
| Vision | `vision-minicpm-v47` | MiniCPM-V-4.7-1B + mmproj f16 | 4 attese su 4 su immagine reale (senza `--image-max-tokens`: 2 su 4) |
| OCR | `ocr-minicpm10` | MiniCPM-OCR-1.0 + mmproj f16 | 2 prove su 2 |
| Memory | servizio residente `:8081` | Nomic embed v1.5, 768 dim | ricerca ibrida `mode=hybrid`: BM25 FTS5 + coseno fusi con RRF |
| Image | servizio `:8084` (shim one-shot di `sd-cli`) | FLUX.2 [klein] 4B Q4_0 + text encoder Qwen3-4B | 71-75 s per 512×512 a 4 passi cfg 1,0; 180 s a 20 passi cfg 6,0. Fallback `:8083` SD1.5 Q4_0: 28,2-32,9 s per frame via CUDA su 1010 s in CPU (**~34×**) |

Swap misurati: **4,4 s a peso caldo**, **36,4 s a file freddo** (page cache), 7,5-11,7 s il primo
task verso un modello non caricato. Due modelli generativi non convivono sulla stessa board:
1,73 GB liberi con LFM2.5-8B, 4,48 GB con MiniCPM5-2B.

## Numeri misurati

Snapshot 2026-11-26. Ogni riga ha un comando di verifica in [`docs/MEASURED.md`](docs/MEASURED.md).

| | |
|---|---|
| Nodi in LAN | **4** (GMKtec, portatile, Raspberry, Jetson) |
| Contesto del modello coordinatore | **204.800** token, GGUF locale |
| Test pytest sul nodo Core | **137 passed** |
| Criteri di completamento del progetto | **16 / 16** (tag `v1.0.0`) |
| Tool calling MiniCPM5-2B | **5 / 5** prove con strumenti eseguiti e round-trip verificato |
| Generazione immagine CUDA vs CPU | **28,2-32,9 s** contro 1010 s (**~34×**) |
| Dashboard | **44 / 44** verifiche con task reale (41/41 senza LLM) |
| Backup → ripristino | **31 / 31** file |
| Memoria ibrida | **45 documenti / 1212 chunk**, vettori a 768 dimensioni |
| Richieste di benchmark | **0 errori HTTP su 57** |
| Carico sul Core in HTTPS | **12 / 12 task in 42,7 s** |
| Assorbimento Jetson | 10,9-12,2 W di picco, nessun throttling |

## Come fluisce un task

1. `POST /tasks` con API key → `SmartQueue` (SQLite WAL), riga `status=queued`, evento `task_created`.
2. Il worker asyncio reclama il task con confronto-e-confronto: nessun doppio possesso.
3. `Router.select(kind)` costruisce la catena di candidati e scrive **la motivazione** sul task.
4. `ModelManager.admit()`: probe `/health`, `/v1/models` (modelli *servibili*), `/running`
   (modelli *caricati*), confronto con l'esperto richiesto, soglie RAM/disco, lock per host.
5. `ExpertClient.chat` → `/v1/chat/completions` (con `tools` se il task li ha); per l'immagine
   `POST /sdapi/v1/txt2img`, con i PNG scritti dal Core in `data/generated/`.
6. Verifica post-risposta: il campo `model` restituito deve coincidere con l'esperto atteso,
   altrimenti `model_mismatch` e task fallito.
7. Le tool call **non vengono eseguite dal Core**: tornano come proposta e le applica il
   coordinatore. Esito `completed`/`failed`, evento, metriche (token, ms).

## Limiti dichiarati

Nessuno nascosto. Sono la parte che rende il progetto utile a chi lo replica.

- Un solo processo, un solo worker per host: nessuna scalabilità orizzontale.
- Un modello generativo per volta sulla Jetson: il lock di host blocca due esperti generativi in parallelo.
- Tool calling di LFM2.5-8B-A1B: **1 prova su 5** — il modello esaurisce il budget in `reasoning_content`.
- TTFT non misurato nei task live (nessuno streaming): esiste solo nei benchmark.
- Certificato TLS self-signed e revoche JWT in memoria: un riavvio le perde, un token resta valido 900 s.
- La memoria non apprende da sola: si indicizza solo ciò che l'operatore manda.
- Gli esperti non hanno shell né accesso ai file: restituiscono testo strutturato (o PNG).
- Il ResourceMonitor misura l'host del Core; sulla Jetson le misure sono prese a mano via SSH.
- Gate risorse nei ~30 s successivi al boot: il Core può rispondere `NoExpertAvailable` e fallire il task tracciato.

## Come replicarlo

```bash
# nodo Core (Raspberry Pi)
cd KOVARA
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
python scripts/make_tls_cert.py
.venv/bin/python scripts/core_launcher.py
.venv/bin/python -m pytest -q

# nodo esperti (Jetson Orin Nano)
scripts/jetson_prepare_expert.sh
scripts/jetson_migrate_to_llama_swap.sh
scripts/jetson_build_sd_cuda.sh
```

Un task immagine (quello che genera i fotogrammi delle clip):

```json
{
  "kind": "image",
  "prompt": "cinematic wide night photograph from the sea, several small wooden boats sailing toward a brightly lit lighthouse on a cliff",
  "negative_prompt": "text, watermark, logo, cartoon",
  "width": 512, "height": 512, "steps": 20, "cfg_scale": 6.0,
  "seed": 4106, "count": 1
}
```

```bash
# montaggio delle clip, sul nodo del coordinatore
python3 build/optimize_frames.py        # misura i keyframe, corregge la luminanza, comprime
python3 build/make_clips.py
python3 build/make_clips.py --only tavolo --lato 260 --fps 7 --colori 128 --suffix=-web
```

## Struttura

```text
index.html              pagina di presentazione (italiano + inglese, stessa struttura)
assets/css|js|img|clips foglio di stile, script, immagini e clip
build/make_clips.py     montaggio keyframe -> GIF (solo Pillow)
build/optimize_frames.py misura i keyframe e li prepara al montaggio
build/make_og_cover.py  locandina social: il testo viene ridotto finche' sta nell'immagine
build/check_site.py     riferimenti, coppie IT/EN, testo presente anche senza JS
build/fill_lang_defaults.py  rimette il testo italiano dentro il markup
build/measure_layout.py overflow orizzontale misurato con Chromium headless
build/misura_img.py    immagini renderizzate vs dimensione nativa (deformazioni)
build/confronto_percorsi.py  stessa richiesta: via diretta a llama-swap, tempi e token reali
build/conta_uso_sessioni.py  quante chiamate agli esperti sono state fatte davvero (dai log)
build/misura_contrasti.py    contrasto testo/fondo misurato dal DOM renderizzato
build/prompts.md        prompt, seed, passi, CFG, tempi, sha256 di ogni immagine
docs/ARCHITECTURE.md    architettura e scelte di design
docs/BENCHMARK.md       benchmark esperti con swap, tok/s, RAM, temperatura
docs/MEASURED.md        ogni numero di questa pagina con il comando che lo verifica
```

---

# English

## What it is

KOVARA is an **orchestrator of local LLM experts**. A single FastAPI process on a 949 MB
Raspberry Pi dispatches tasks to small models served on an NVIDIA Jetson Orin Nano (8 GB) through
`llama-swap`: text, code, vision, OCR, embeddings and **image generation**.

No cloud API. No provider key. No data leaving the house. Self-produced TLS, LAN-only listening.

**The model doing the coordinating is local too**: Pi Agent uses `qwen3.8-flash-next-iq3_xxs`,
served by the **Strata** service on a 64 GB GMKtec EVO-X2 Pro (`192.168.1.22:8080`), 204,800-token context.

The interesting part is not "an LLM at home": it is that **one model at a time** is selected,
loaded, verified and measured — and when something does not add up, the task **fails with a
declared reason** instead of answering with the wrong model.

## The clips: generated by KOVARA, assembled at home

KOVARA has no video expert. The `image` expert generates single frames; `build/make_clips.py`
assembles them with Ken Burns moves and cross dissolves. Pillow only: no ffmpeg, no network.
Since 28 Nov 2026 the `image` expert runs **FLUX.2 [klein] 4B Q4_0** through a one-shot shim on
`:8084` (stable-diffusion.cpp SD1.5 on `:8083` stays available as a fallback).

| Clip | Keyframes | Measured |
|---|---|---|
| "The board at work" | 7 (512×512, FLUX.2) | 83 frames, 10.0 s, 71-75 s per generated frame on the Jetson |
| "The lighthouse and the many lights" | 7 (512×512, 768×432) | 88 frames, 10.6 s, 29-45 s per generated frame on the Jetson |
| "The man on the bicycle" | 6 (512×512) | 90 frames, 9.9 s |
| "The cards of memory" | 5 (512×512) | 74 frames, 8.9 s, 29-34 s per frame |
| "The table of six threads" | 5 (512×512) | 75 frames, 9.0 s, 29-32 s per frame |

Of the 16 SD1.5 keyframes for the two clips of 27 Nov, 10 were used and 6 discarded. Of the 9
FLUX.2 keyframes of 28 Nov, 7 were used and 2 regenerated with the same seed and a corrected
prompt. Each one is measured by `build/optimize_frames.py` (luminance median, clipped blacks,
clipped whites, distance from the previous frame) and brightened only below threshold; the
brightened copies go to `build/qc/` and are read by the web expert (MiniCPM-V) before assembly.

Prompts, seeds, steps, CFG, timings and `sha256` of every image are in
[`build/prompts.md`](build/prompts.md): the clips can be rebuilt from scratch.

## Architecture

```text
  Pi Agent 1.6.1 (laptop, 1.9 GiB)              LAN browser
        |  kovara-extension, 6 tools               |  HTTPS + WSS
        v                                          v
  KOVARA Core -- FastAPI :8082, self-signed TLS, SQLite WAL, one process
  |-- Router SMART  --> ModelManager (gate) --> ResourceMonitor
  |-- SmartQueue (asyncio + SQLite, 1 worker per host)
  |-- EventBus  --> DashboardHub (live WS, auth in the first frame)
  |-- MetricsCollector (1 sample / 10 s, 24 h retention)
  '-- ExpertClient --v http://192.168.1.24:8080  llama-swap v275  (8 GGUF profiles)
                     +-> http://192.168.1.24:8081  Nomic embed v1.5 (protected)
                     +-> http://192.168.1.24:8084  flux shim (FLUX.2 klein 4B, one-shot)
                     '--> http://192.168.1.24:8083  sd-server SD1.5 (fallback)

  The coordinator's brain, on the same LAN:
  http://192.168.1.22:8080/v1  -- GMKtec EVO-X2 Pro, 64 GB, Strata service
      qwen3.8-flash-next-iq3_xxs -- 204,800 token context -- image input
```

| Node | Role | Measured reality |
|---|---|---|
| GMKtec EVO-X2 Pro — 192.168.1.22 | Coordinator's brain | 64 GB RAM (68 GB in the master plan), Strata on `:8080`, `qwen3.8-flash-next-iq3_xxs`, 204,800 context, `"loaded": true` |
| Laptop `marco-K50IJ` — 192.168.1.23 | Agent (Pi Agent 1.6.1 + kovara-extension) | 1.9 GiB RAM, 6 `kovara_*` tools, executes the tool calls |
| Raspberry Pi `marco-raspPy` — 192.168.1.16 | Core, queue, router, dashboard | 949 MB total RAM, Core process ~65 MB RSS, `systemd` active + enabled |
| Jetson Orin Nano — 192.168.1.24 | The experts | Ubuntu 22.04.5, L4T R36.5.0, aarch64, 7.4 GiB RAM, 10-12 W peak, 53.7-55.7 °C |

Full detail: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## The Pi Agent layer

KOVARA is not an agent: it is the layer **below** the agent. Decisions are made by **Pi Agent 1.6.1**,
running on the laptop and talking through the `kovara-extension`:

| Tool | What it does |
|---|---|
| `kovara_health_check` | Core status and node resources |
| `kovara_model_status` | service reachable, model loaded, match |
| `kovara_select_expert` | which expert the Router would pick, and why |
| `kovara_run_task` | queue + experts; for `kind=image` writes PNGs on the Core disk |
| `kovara_memory_search` | hybrid FTS5 (BM25) + Nomic vector search, `mode` declared |
| `kovara_memory_store` | indexes a document as a new version |

Real transport: HTTPS with the LAN certificate as CA (`KOVARA_TLS_CA_FILE`) and a session key read
from a file with **0600** permissions — with 0644 the extension refuses it and calls stay 401.

The coordinator model is served by Strata (`api: openai-completions`) and is a local GGUF:
`qwen3.8-flash-next-iq3_xxs`, 204,800 token context, image input, cost 0 because there is no
provider to pay. KOVARA experts stay **subordinate tools**: text in, text (or PNG) out, never a
shell, never files.

## The experts

| Expert | llama-swap profile | Model | What was verified |
|---|---|---|---|
| General + Coder | `coder-minicpm5-2b` (preload) | MiniCPM5-2B Q4_K_M, ctx 8192 | native tool calling **5 out of 5** with tools actually executed; 18.6 tok/s; minimum TTFT 0.08 s |
| Tools (alternative) | `tools-lfm3-1.7b` | LFM3-1.7B Q4_K_M | 5 out of 5; 26.0 tok/s, prompt 604 tok/s |
| General (alternative) | `general-lfm25` | LFM2.5-8B-A1B Q3_K_M, ctx 32768 | 23.5 tok/s, **tool calling 1 out of 5** |
| Vision | `vision-minicpm-v47` | MiniCPM-V-4.7-1B + mmproj f16 | 4 out of 4 expected findings on a real image (without `--image-max-tokens`: 2 out of 4) |
| OCR | `ocr-minicpm10` | MiniCPM-OCR-1.0 + mmproj f16 | 2 out of 2 |
| Memory | resident service `:8081` | Nomic embed v1.5, 768 dims | hybrid search `mode=hybrid`: BM25 FTS5 + cosine fused with RRF |
| Image | service `:8084` (one-shot `sd-cli` shim) | FLUX.2 [klein] 4B Q4_0 + Qwen3-4B text encoder | 71-75 s per 512×512 at 4 steps cfg 1.0; 180 s at 20 steps cfg 6.0. Fallback `:8083` SD1.5 Q4_0: 28.2-32.9 s per frame over CUDA vs 1010 s on CPU (**~34×**) |

Measured swaps: **4.4 s warm**, **36.4 s with a cold file** (page cache), 7.5-11.7 s for the first
task toward a model that is not loaded. Two generative models do not coexist on the same board:
1.73 GB free with LFM2.5-8B, 4.48 GB with MiniCPM5-2B.

## Measured numbers

Snapshot 2026-11-26. Every line has a verification command in [`docs/MEASURED.md`](docs/MEASURED.md).

| | |
|---|---|
| LAN nodes | **4** (GMKtec, laptop, Raspberry, Jetson) |
| Coordinator model context | **204,800** tokens, local GGUF |
| pytest tests on the Core node | **137 passed** |
| Project completion criteria | **16 / 16** (tag `v1.0.0`) |
| MiniCPM5-2B tool calling | **5 / 5** attempts with tools executed and round-trip verified |
| Image generation CUDA vs CPU | **28.2-32.9 s** versus 1010 s (**~34×**) |
| Dashboard | **44 / 44** checks with a real task (41/41 without an LLM) |
| Backup → restore | **31 / 31** files |
| Hybrid memory | **45 documents / 1212 chunks**, 768-dimension vectors |
| Benchmark requests | **0 HTTP errors over 57** |
| HTTPS load on the Core | **12 / 12 tasks in 42.7 s** |
| Jetson power draw | 10.9-12.2 W peak, no throttling |

## How a task flows

1. `POST /tasks` with an API key → `SmartQueue` (SQLite WAL), row `status=queued`, event `task_created`.
2. The asyncio worker claims the task with compare-and-swap: no double ownership.
3. `Router.select(kind)` builds the candidate chain and writes **its reasoning** on the task.
4. `ModelManager.admit()`: probe `/health`, `/v1/models` (*servable* models), `/running`
   (*loaded* models), comparison with the requested expert, RAM/disk thresholds, per-host lock.
5. `ExpertClient.chat` → `/v1/chat/completions` (with `tools` when the task has them); for images
   `POST /sdapi/v1/txt2img`, with PNGs written by the Core into `data/generated/`.
6. Post-answer verification: the returned `model` field must match the expected expert, otherwise
   `model_mismatch` and the task fails.
7. Tool calls are **not executed by the Core**: they come back as a proposal and the coordinator
   applies them. Outcome `completed`/`failed`, event, metrics (tokens, ms).

## Declared limits

None hidden. They are what makes the project useful to anyone copying it.

- One process, one worker per host: no horizontal scaling.
- One generative model at a time on the Jetson: the host lock blocks two generative experts in parallel.
- Tool calling on LFM2.5-8B-A1B: **1 out of 5** — the model burns the budget in `reasoning_content`.
- TTFT not measured in live tasks (no streaming): it exists only in the benchmarks.
- Self-signed TLS certificate and in-memory JWT revocations: a restart loses them, a token stays valid 900 s.
- The memory does not learn by itself: only what the operator sends gets indexed.
- Experts have no shell and no file access: they return structured text (or PNG).
- ResourceMonitor measures the Core host; on the Jetson measurements are taken by hand over SSH.
- Resource gate in the ~30 s after boot: the Core may answer `NoExpertAvailable` and fail the task, tracked.

## How to reproduce it

```bash
# Core node (Raspberry Pi)
cd KOVARA
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
python scripts/make_tls_cert.py
.venv/bin/python scripts/core_launcher.py
.venv/bin/python -m pytest -q

# Expert node (Jetson Orin Nano)
scripts/jetson_prepare_expert.sh
scripts/jetson_migrate_to_llama_swap.sh
scripts/jetson_build_sd_cuda.sh
```

An image task (the one that produces the clip frames):

```json
{
  "kind": "image",
  "prompt": "cinematic wide night photograph from the sea, several small wooden boats sailing toward a brightly lit lighthouse on a cliff",
  "negative_prompt": "text, watermark, logo, cartoon",
  "width": 512, "height": 512, "steps": 20, "cfg_scale": 6.0,
  "seed": 4106, "count": 1
}
```

```bash
# clip assembly, on the coordinator node
python3 build/optimize_frames.py        # measure keyframes, fix luminance, compress
python3 build/make_clips.py
python3 build/make_clips.py --only tavolo --lato 260 --fps 7 --colori 128 --suffix=-web
```

## Layout

```text
index.html              presentation page (Italian + English, same structure)
assets/css|js|img|clips stylesheet, script, images and clips
build/make_clips.py     keyframe assembly -> GIF (Pillow only)
build/optimize_frames.py measures keyframes and prepares them for assembly
build/make_og_cover.py  social cover: text is shrunk until it fits the image
build/check_site.py     references, IT/EN pairs, text present even without JS
build/fill_lang_defaults.py  puts the Italian text back inside the markup
build/measure_layout.py horizontal overflow measured with headless Chromium
build/misura_img.py    rendered images vs native size (distortion check)
build/confronto_percorsi.py  same request via direct llama-swap: real times and tokens
build/conta_uso_sessioni.py  how many expert calls were actually made (from session logs)
build/misura_contrasti.py    text/background contrast measured from the rendered DOM
build/prompts.md        prompts, seeds, steps, CFG, timings, sha256 of every image
docs/ARCHITECTURE.md    architecture and design choices
docs/BENCHMARK.md       expert benchmark with swap, tok/s, RAM, temperature
docs/MEASURED.md        every number on this page with the command that verifies it
```

---

<p align="center">
  <sub>Le foto e le clip sono generate dall'esperto <code>image</code> di KOVARA sulla Jetson Orin Nano e montate da <code>build/make_clips.py</code>.<br>
  Photos and clips were generated by KOVARA's <code>image</code> expert on the Jetson Orin Nano and assembled by <code>build/make_clips.py</code>.</sub>
</p>
