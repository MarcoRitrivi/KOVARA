# Ogni numero di questa pagina, con il comando che lo verifica

Nessun numero è dichiarato "a priori". Per ognuno: **dove** è stato misurato, **quando**, e **come**
ripeterlo. Data dell'ultimo giro di verifiche: **2026-11-26**.

## Nodi

| Cosa | Valore | Come verificarlo |
|---|---|---|
| Nodo Core | Raspberry Pi `marco-raspPy`, 192.168.1.16, 949 MB RAM | `ssh marco@192.168.1.16 'free -h \| head -2'` |
| Servizio Core | `kovara-core.service` active + enabled, `https://0.0.0.0:8082` | `curl -sk --cacert data/tls/kovara-lan.crt https://192.168.1.16:8082/health` |
| Nodo esperti | Jetson Orin Nano, 192.168.1.24 | `ssh jetson@192.168.1.24 'cat /proc/device-tree/model \| tr -d "\0"; free -h \| head -2'` |
| OS Jetson | Ubuntu 22.04.5 LTS, L4T `# R36 (release), REVISION: 5.0`, kernel `5.15.185-tegra`, aarch64 | `ssh jetson@192.168.1.24 'lsb_release -a; head -1 /etc/nv_tegra_release; uname -r'` |
| Porta NVMe Jetson | 233 GB totali, 109 GB usati | `ssh jetson@192.168.1.24 'df -h / \| tail -1'` |
| Nodo agente | portatile `marco-K50IJ`, 192.168.1.23, 1,9 GiB RAM | `free -h \| head -2` sul portatile |
| Nodo coordinatore | GMKtec EVO-X2 Pro, 192.168.1.22, 64 GB (68 GB nel master plan §3.1) | `curl -s http://192.168.1.22:8080/health` |
| Modello del coordinatore | `qwen3.8-flash-next-iq3_xxs`, `max_context: 204800`, `images: true`, `loaded: true` | `curl -s http://192.168.1.22:8080/health` |
| Provider Pi | `strata`, `api: openai-completions`, endpoint `http://192.168.1.22:8080/v1` | `~/.pi/agent/models.json` (campo `baseUrl`), `~/.pi/agent/settings.json` |
| Strumenti estensione | 6 (`kovara_health_check`, `kovara_model_status`, `kovara_select_expert`, `kovara_run_task`, `kovara_memory_search`, `kovara_memory_store`) | `grep -o "kovara_[a-z_]*" extension/kovara-extension/index.ts \| sort -u` |

## Servizi sulla Jetson (output reale del 2026-11-26)

```text
$ ssh jetson@192.168.1.24 'systemctl list-units --type=service --state=active | grep -E "llama|sd-server"'
  jetson-sd-server.service   loaded active running  KOVARA Image expert (stable-diffusion.cpp sd-server, porta 8083)
  llama-embed.service        loaded active running  llama.cpp server - Embedding Dedicated Model
  llama-swap.service         loaded active running  KOVARA expert model manager (Jetson)

$ ssh jetson@192.168.1.24 '/home/jetson/ai/llama-swap/llama-swap --version'
  version: v275 (e0274d5), built at 2026-11-20T07:15:47Z

$ ssh jetson@192.168.1.24 'git -C /home/jetson/ai/llama.cpp log -1 --format=%h; git -C /home/jetson/ai/stable-diffusion.cpp log -1 --format=%h'
  d63fbfe79        # llama.cpp
  00a944f          # stable-diffusion.cpp

$ curl -s http://192.168.1.24:8080/v1/models | python3 -c "import json,sys; print(len(json.load(sys.stdin)['data']))"
  7                # profili llama-swap
```

## Test e verifiche

| Numero | Valore | Comando |
|---|---|---|
| Test pytest | **137 passed in 77,33 s** (run 2026-11-26) | `cd KOVARA && .venv/bin/python -m pytest -q -p no:warnings` |
| Test pytest (run successiva) | **146 passed** (run 2026-11-28, 1 m 10 s, `exit 0`; 146 puntini in output `-q`) | `cd KOVARA && .venv/bin/python -m pytest -q -p no:warnings` |
| Verifiche dashboard | 44 / 44 con task reale, 41 / 41 senza LLM | `.venv/bin/python scripts/verify_dashboard.py` |
| Carico in HTTPS | 12 / 12 task in 42,7 s | `.venv/bin/python scripts/load_test_core.py` |
| Backup → ripristino | 31 / 31 file | `.venv/bin/python scripts/verify_backup.py` e `scripts/restore.sh` |
| Criteri di completamento | 16 / 16 (tag `v1.0.0`, `STATO.md` §CHIUSURA) | lettura di `STATO.md` |
| Recovery dopo riavvio macchina | task ripreso, esito VALIDO | `scripts/prepare_reboot_test.py`, `scripts/verify_post_reboot.py` |

## Prestazioni degli esperti

Tutte da `docs/BENCHMARK.md` (run `2026-11-24T17:34:49Z`, replica con `scripts/benchmark_experts.py`).

| Metrica | Valore | Nota |
|---|---|---|
| Tool calling MiniCPM5-2B | 5 / 5 prove | strumenti eseguiti davvero, round-trip 2 / 2 |
| Tool calling LFM3-1.7B | 5 / 5 prove | nativo del server |
| Tool calling LFM2.5-8B-A1B | **1 / 5** prove | budget esaurito in `reasoning_content` |
| tok/s generazione | 26,0 (LFM3) · 23,5 (LFM2.5) · 18,6 (MiniCPM5) · 10,3 · 10,1 | campo `timings` di llama-server |
| TTFT minimo | 0,08 s (MiniCPM5, modello caldo) | misurato solo nei benchmark |
| Swap modello | 4,4 s caldo / 36,4 s freddo | dipende dalla page cache del file GGUF |
| RAM libera Jetson | 4,48 GB con MiniCPM5-2B, 1,73 GB con LFM2.5-8B | `free` campionata dall'esterno |
| Assorbimento / temperatura | 10,9-12,2 W, 53,7-55,7 °C, nessun throttling | modalità 15 W |
| Errori HTTP | 0 su 57 richieste | due run conservati |

## Esperto immagine

| Metrica | Valore | Come verificarlo |
|---|---|---|
| CUDA, 512×512, 20 passi, CFG 6,0 | 28,2-32,9 s per immagine | `kovara_run_task(kind=image, ...)` e campo `tempo` del risultato |
| CPU (baseline `sd-cli`) | 45,5 s/passo, sampling 910 s, totale 1010 s | `scripts/jetson_bench_sd.sh` |
| Rapporto | ~34× | divisione fra le due misure sopra |
| Build CUDA possibile | senza CUTLASS (`build-cuda-min`) | `scripts/jetson_build_sd_cuda.sh`; con CUTLASS `cicc` è stato ucciso dall'OOM (1,73 GB e 4,00 GB di RSS nel journal kernel) |
| Flag necessari | `--offload-to-cpu --vae-tiling --mmap` | senza `--mmap`: `RAM graph capacity exceeded` |
| Sessione 2026-11-26 | 17 immagini in 14 task, 546,3 s totali | `build/prompts.md` |

## Esperto immagine su FLUX.2 (2026-11-28)

| Numero | Valore | Come verificarlo |
|---|---|---|
| Rotta dichiarata dal Core | `http://192.168.1.24:8084`, shim one-shot di `sd-cli`, `model_id = sd-cpp-local` | sul Core: `grep -o '"base_url": "[^"]*"' ~/KOVARA/config/experts.json \| sort \| uniq -c` |
| Servizio dello shim | `kovara-flux-shim.service` (unita' systemd **user** sulla Jetson), `active (running)`, `enabled` | `ssh jetson@192.168.1.24 'systemctl --user is-active kovara-flux-shim.service'` |
| FLUX.2, 512×512, 4 passi, cfg 1,0 | 71 383-75 281 ms per immagine (9 task) | sul Core: `SELECT id, elapsed_ms FROM tasks WHERE kind='image'` in `data/kovara.db` |
| FLUX.2, 512×512, 20 passi, cfg 6,0 (default del Core) | ~180 s per immagine | tabella in `docs/FLUX_IMAGE.md` del repo KOVARA |
| SD1.5 con gli stessi 4 passi e cfg 1,0 | 11 909 ms ma output illeggibile (rosso sfocato) | task `81ab496b` del 28-11 13:54, prima del riavvio del Core |
| Config nuova attiva solo dopo riavvio | `kovara-core.service` PID 35433 (27-11 18:04) con config modificata il 28-11 13:19; PID 39126 dal 28-11 14:32 | `systemctl show kovara-core.service -p ActiveEnterTimestamp -p MainPID --value` |
| Sessione 2026-11-28 | 9 keyframe in 9 task, 683 688 ms (11,4 min) di inferenza | tabella task in `build/prompts.md` |
| Keyframe usati | 7 su 9; 2 scartati per neri chiusi (mediana 21 e 13, neri 36,1% e 45,2%) | `python3 build/optimize_frames.py --dirs board --check` |
| Effetto del prompt corretto a seed invariato | mediana 21 -> 40 con neri 36,1% -> 9,7% (b1); 13 -> 29 con 45,2% -> 39,9% (b3) | stesso confronto fra `build/raw/scarti/board-*.png` e `build/raw-src/board/` |
| Lift di gamma contro moltiplicazione | ×1,5: mediana 31 / 19 / 37, tutte sotto la soglia di 42 e lampada gia' bruciata; gamma 0,70: 43 / 31 / 48 | `build/qc/confronto-luminosita-board.png` |
| Peso della clip nuova | 4 897 049 byte, 83 frame, 57,6 KB per fotogramma a 400×400 | output di `python3 build/make_clips.py --only board` |
| Lettura dei frame FLUX da parte dell'esperto web | soggetto riconosciuto in tutti e 7 i frame delle copie schiarite | `kovara kind=web` con `image_local_path` su `build/qc/qc-board-corretti.png` |

## Memoria ibrida

| Numero | Valore | Come verificarlo |
|---|---|---|
| Documenti indicizzati | 45 | `GET /memory/stats` (con API key) o `scripts/index_docs.py --stats` |
| Chunk | 1212 | come sopra |
| Dimensioni vettori | 768 | `GET http://192.168.1.24:8081/v1/models` (`n_embd: 768`) |
| Fusione | RRF, `1/(60+rank_fts) + 1/(60+rank_cosine)` | `core/memory.py` |
| Mode dichiarato | `hybrid` / `fts_only` / `none` | risposta di `POST /memory/search` |

## Sicurezza

| Numero | Valore | Come verificarlo |
|---|---|---|
| TLS | EC P-256 self-signed, valido fino al 2029-02-27, SAN `localhost, marco-raspPy, 192.168.1.16, 127.0.0.1` | `openssl x509 -in data/tls/kovara-lan.crt -noout -text \| sed -n '/Subject Alternative Name/,+1p'` |
| Sessioni dashboard | JWT HS256, ttl 900 s, `iss=kovara-core`, revoca `jti` in memoria | `core/auth_jwt.py`, `scripts/` test di sessione |
| Chiavi API | digesto SHA-256, file 0600 | `data/api_keys.json` (permessi) e `core/security.py` |
| Throttle | `login_max_failed_attempts=5`, blocco 600 s | `core/security.py` |

## Pagina di presentazione (questa landing)

| Metrica | Valore | Come verificarlo |
|---|---|---|
| Riferimenti locali nel markup | 28 locali + 14 fra ancore ed esterni, 0 mancanti; 21 file asset richiamati | `python3 build/check_site.py` |
| Testo gia' nel markup, senza JavaScript | 11876 caratteri, 0 tag bilingui vuoti | `python3 build/check_site.py` (riga `senza JS`) |
| Testo nel markup prima della correzione | 8246 caratteri, 95 tag bilingui vuoti | `python3 build/fill_lang_defaults.py --check` (prima) e dopo |
| Elementi fuori dalla viewport | 0 a 500, 768, 1024 e 1280 px | `python3 build/measure_layout.py` |
| Blocchi `pre` con contenuto piu' largo del box | 4 a 1280 px (582-702 px contro 355 px di box) -> 0 | `python3 build/measure_layout.py`, riga `pre scorrevoli`; correzione: `white-space: pre-wrap` su `.repro pre` |
| Larghezza minima misurabile | 500 px: Chromium headless nuova modalita' clampa la finestra sotto questo valore | `build/measure_layout.py` (campo `innerWidth`) |
| Diagramma di architettura | versione larga 79 caratteri (sopra 760 px), versione compatta max 37 caratteri a 0,74 rem (sotto 760 px) | `assets/css/site.css`, regola `@media (max-width: 760px)` |
| Peso degli asset richiamati dalla pagina | 15 988 085 byte di cui 14 850 238 (92,9%) sono le quattro GIF delle clip e 785 682 le strisce di keyframe | `grep -o 'src="assets/[^"]*"' index.html \| sed 's/src="//;s/"//' \| sort -u \| xargs du -b` |
| Peso di HTML + CSS + JS | 75 700 byte (631 righe di `index.html`) | `du -cb index.html assets/css/site.css assets/js/site.js` |
| Varianti leggere delle clip | quattro `*-web.gif` a 260 px e 128 colori: 1 613 158 + 1 530 357 + 1 053 117 + 1 114 722 = 5 311 354 byte, usate nel README | `ls -l assets/clips/` |
| Deformazione delle immagini renderizzate | clip e strisce: prima 4 GIF a +11% di rapporto e strisce a -28% / -16% (l'attributo `height` del markup vinceva su `width:100%`); dopo `height:auto` → 0% e -1% | `python3 build/misura_img.py --widths 1112,500` |
| Fasce delle card | con `height:132px` fisso: 333×132 su foto 512×512 = rapporto +152% (si vedeva il 40% dell'altezza); con `aspect-ratio:16/9`: 333×187, +78% (56% mostrato) e le foto 768×448 a +4% | `build/misura_img.py`, colonna `scarto` |
| Pollici degli esperti su mobile | prima 430×120 (+258%: taglio del 28% di una foto quadrata), ora 64×64 accanto al testo (0%) | `build/misura_img.py --widths 500` |
| Hero | `object-fit: cover`: 1112×785 su 768×448 (-17%) e 500×916 (-68%). E' un taglio voluto, non uno schiacciamento: la misura serve a dire quanto si vede | `build/misura_img.py` |
| Griglia delle clip | 2 colonne con `max-width: 852px` (413 px per GIF da 400 e 440 px). Con l'`auto-fit` precedente, a 4 card ne risultavano 3 e l'ultima restava sola | `assets/css/site.css`, regola `.clip-grid` |
| `decoding="async"` tolto dal markup | misura: con `decoding="async"` 2 immagini su 24 restano **non dipinte** negli screenshot headless ad alta finestra (luminanza del box 23,0 su una fonte la cui banda visibile media 156,0); senza, 0 box scuri su 24. `loading="lazy"` resta | confronto sui PNG: box misurati con `PIL.ImageStat` contro le coordinate prese dal DOM |
| Attributi `width`/`height` degli `img` | 2 su 24 erano errati (`road-light.jpg` dichiarato 768x448, file reale 512x512); ora 24/24 corrispondenti al file | script di controllo inline: confronta attributi e dimensione reale dei JPEG |

Nota sulla misura del layout: `build/measure_layout.py` non guarda screenshot, legge il DOM dopo il layout
(`getBoundingClientRect().right` contro `window.innerWidth`) e scarta gli elementi dentro un antenato con
`overflow: hidden`, perche' li il taglio e' voluto (il fascio animato dell'hero).

Compromesso accettato sui blocchi di comando: `white-space: pre-wrap` porta i comandi a capo sui spazi,
invece di scorre fuori dallo schermo. Nessun testo e' piu' nascosto, pero' copiando un comando lungo dal
blocco si puo' ricevere un capolinea in piu' nel testo incollato.

## Clip: generazione, controllo e montaggio (2026-11-27)

| Metrica | Valore | Come verificarlo |
|---|---|---|
| Keyframe generati per le due clip nuove | 16, di cui 10 usati e 6 scartati | tabella in `build/prompts.md` |
| Tempo di inferenza | 529,0 s (8,8 min) per 16 PNG 512×512 sulla Jetson, 29,3-67,8 s per frame | campo `tempo` dei task `kind=image` |
| Integrita' dei file recuperati dal Core | 10/10 con sha256 uguale a quello dichiarato dal risultato del task | `scp` + `sha256sum`, tabelino in `build/prompts.md` |
| Byte risparmiati dall'ottimizzazione dei keyframe | `memoria` 1 639 517 -> 845 537 (-48%), `tavolo` 1 518 965 -> 692 068 (-54%) | `python3 build/optimize_frames.py` |
| Keyframe sotto soglia di luminanza e schiariti | 2 su 10: mediana 33 -> 42 (x1,5) e 31 -> 42 (x1,7) | riga `corretto:` dello stesso script |
| Palette GIF scelta per misura | 256 colori al posto di 96: 2 699 051 -> 2 719 546 byte su `clip-le-carte.gif` (+0,8%) | `build/make_clips.py --colori N --out test.gif` per N = 96, 128, 192, 256 |
| Dither | non usato, perche' misurato inutile: in Pillow 9.0.1 `quantize(method=MEDIANCUT, dither=FLOYDSTEINBERG)` da' byte identici a `dither=NONE`; il micro-rumore prima della quantizzazione costa +59% (ampiezza 1) e +107% (ampiezza 2) e non elimina le bande | confronto in `build/qc/confronto-noise.png` |
| Tempo di montaggio | 5 min 37 s per le 4 clip full, 2 min 31 s per le 4 varianti web | `time python3 build/make_clips.py` |
| Affidabilita' della lettura dei frame da parte dell'esperto web | sui PNG originali (bui) risposte inaffidabili: diceva "troppo scuro" e "sì" a tutto; sulle copie schiarite 1,6x in `build/qc/` le risposte descrivono il soggetto e confermano i frame deboli | `kovara kind=web` con `image_local_path` |

Nota sul perche' di due controlli: la sola lettura visiva di MiniCPM-V su frame scuri ha prodotto
risposte contraddittorie (frame dichiarati "troppo scuri" con mediana di luminanza 60-76 su 255).
La misura numerica ha tenuto la decisione sul lato oggettivo, la lettura dell'esperto ha confermato
i due frame realmente illeggibili.

## Vantaggio misurato: con KOVARA / senza KOVARA (2026-11-27)

| Cosa | Misura | Come riverificarla |
|---|---|---|
| Stessa richiesta, via diretta a llama-swap | 16,1 s e 16,3 s a modello caldo (20,5 s la prima chiamata, con swap); 52 token in, 300 out, 1231 char in `reasoning_content`, **0 char in `content`** | `python3 build/confronto_percorsi.py` |
| Stessa richiesta, stesso GGUF, via `kind=code` | 11 634 ms di inferenza dichiarati dal Core, 217 token, `content` pieno di codice | output di `kovara_run_task` (il Core riporta il proprio tempo) |
| Codice restituito, analisi | `ast.parse` OK, ma `statistics` usato senza `import`. Eseguito: `mediana([3,1,2]) = None` perche' il `except Exception` inghiottiva il NameError | `build/confronto_percorsi.py` (analisi statica) + esecuzione manuale del codice |
| Profili GGUF esposti da llama-swap | **8 id**, non 7: `coder-minicpm5-2b`, `general-lfm25`, `ocr-minicpm10`, `qwen3.8-4b-distill`, `qwen35-4b-web`, `spark-x2.6-4b`, `tools-lfm3-1.7b`, `vision-minicpm-v47` | `curl -s http://192.168.1.24:8080/v1/models` |
| Nodo dove gira Pi | 1 CPU, 1934 MB di RAM totali, 641 MB disponibili, nessun GPU utilizzabile: qui non partono né stable-diffusion né FLUX.2 (2,46 GB di pesi + 1,67 GB di text encoder + 168 MB di VAE) | `nproc`, `free -m`, `lspci` |
| Perche' i modelli non stanno sul nodo di Pi | RSS massimo misurato sull'inferitore: 2192-5202 MB a seconda del profilo | colonna `RSS max` di `docs/BENCHMARK.md` |
| OCR contro visione, stesso screenshot | 24,6 s (MiniCPM-OCR-1.0) contro 67,2 s (MiniCPM-V-4.7) sullo stesso file 768x448 | `kovara kind=ocr` e `kind=web` con `image_local_path` |
| Scelta dell'esperto con i motivi | `kind=web -> webreader`; `vision` ammissibile; `general` escluso perche' non accetta immagini | `kovara_select_expert` con `requires_image: true` |
| Memoria: indicizzazione di una nota | 4 chunk, vettori a 768 dimensioni, nuova versione con la precedente marcata superata | `kovara_memory_store` e `kovara_memory_search` |
| Chiamate reali agli strumenti KOVARA (6 sessioni di questo lavoro) | 254 `kovara_run_task`; dove il record porta il `kind`: 62 `image`, 23 `web`, 18 `general`, 17 `code`, 5 `plain`, 3 `vision`, 3 `coder`, 2 `markdown`, 1 `ocr` | `python3 build/conta_uso_sessioni.py --cartella ~/.pi/agent/sessions/--home-marco-test--` |
| Quante chiamate sono controllo e non lavoro | 138 su 392 totali (35%): 36 `model_status`, 26 `select_expert`, 26 `memory_search`, 26 `memory_store`, 24 `health_check` | colonne di `kovara_*` dello stesso script |
| Etichette SI' / NO / PARI della tabella decisionale | contrasto misurato: 8,6:1 (verde), 7,8:1 (arancio), 9,1:1 (grigio). Con i colori iniziali `NO` era a 6,3:1 | `python3 build/misura_contrasti.py --selettori "td.mono.ok, td.mono.ko, td.mono.pari"` |
| Contrasto di tutta la pagina | 32 coppie colore/fondo distinte, rapporto peggiore 7,0:1 (il sottotitolo hero), tutti sopra la soglia 7:1 | `python3 build/misura_contrasti.py` (colore da `getComputedStyle`, fondo compositer sui genitori; per i gradienti si usa lo stop peggiore) |
| Correzione nata dalla misura | gradiente del pulsante primario: fine `#d4761f` dava 5,8:1 sul testo scuro, portato a `#e79a3f` (ora sopra soglia). Prima/dopo: `python3 build/misura_contrasti.py` + `assets/css/site.css`, regola `.btn-primary` |
| Costo energetico di 16 keyframe | 529,0 s x 12,0 W = **1,76 Wh** (0,11 Wh per immagine); 1000 immagini = 0,11 kWh ~ 0,03 EUR a 0,25 EUR/kWh | tempi di `build/prompts.md` x assorbimento di `docs/BENCHMARK.md` |
| POST /tasks senza chiave dal portatile | 401, e dopo qualche tentativo 429 con "troppi tentativi di autenticazione" | `curl -k https://192.168.1.16:8082/tasks?limit=2` |
| Probe dirette ai servizi di inferenza | da questo nodo `:8001` e `:8003` non rispondono; per l'esperto `memory` lo status riporta `matches=false` e `served=-` | `curl http://192.168.1.24:8001/v1/models`, `kovara_model_status` |

Lettura dei numeri: il vantaggio misurato e' di **capacita** (cosa si puo' fare su questo hardware:
immagini, OCR dedicato, otto modelli a swap, memoria fra le sessioni, verifica del modello realmente
servito) e non di velocita' o di qualita' del ragionamento. Sul tempo la via diretta allo stesso
GGUF e' paragone pari (16,1-16,3 s contro 11,6 s dichiarati dal Core, che pero' conta solo la
propria inferenza); sulla qualita' il modello del coordinatore (contesto 204.800 token) ha tenuto
la lettura di layout e contrasto, mentre l'esperto web ha dichiarato problemi smentiti dalle misure.

## Cosa NON è misurato (e quindi non compare)

- TTFT nei task live: il Core non fa streaming.
- Qualità semantica del codice generato: viene validata solo la sintassi con `ast.parse`.
- Resa estetica delle immagini: generate, non giudicate da una metrica. La scelta dei keyframe
  combina la misura di luminanza, la lettura dell'esperto web e il giudizio dell'operatore; quello
  che non ha metrica e' se un'immagine "centra il concetto" che volevi raccontare.
- Concorrenza fra esperti: `max_concurrency: 1` per esperto e lock per host.
- Monitoraggio continuo della Jetson: le misure RAM/W/temperatura sono prese a mano via SSH.
