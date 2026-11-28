# KOVARA - BENCHMARK esperti (master plan §21)

Data run: 2026-11-24T17:34:49+00:00
Script: `scripts/benchmark_experts.py` (riproducibile: prompt fissi, 2 prove per test)
Endpoint: `http://192.168.1.24:8080` (llama-swap, swap automatico)
Jetson: `jetson@192.168.1.24` (campionamento RAM/RSS/CPU/temperatura/assorbimento, sola lettura)
Build llama-server: `b12010-d63fbfe79`

## Configurazione del benchmark

- Modelli confrontati: general-lfm25, coder-minicpm5-2b, tools-lfm3-1.7b, qwen3.8-4b-distill, spark-x2.6-4b
- Test: ragionamento aritmetico (1,95 GiB attesi), coding (`ast.parse`, nessuna esecuzione del codice generato), tool calling con strumenti realmente eseguiti e round-trip verificato.
- Prima di ogni modello: `POST /api/models/unload` per partire con RAM libera (`llama-embed.service` mai coinvolto).
- `swap_ms` = tempo del primo token della richiesta di warm-up: include scarico del modello residente, avvio di llama-server e caricamento in RAM.

## Risultati comparativi

| Modello | swap (s) | TTFT (s) | tok/s server | tok/s client | tok/s prompt | RAM lib. min (MB) | RSS max (MB) | Assorb. max (W) | Temp max (°C) | Coding ok | Tool calls (emesse/eseguite) | Round-trip | Errori |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| general-lfm25 | 9.7 | 0.56 | 23.5 | 23.7 | 123.1 | 1745.0 | 5201.8 | 11.0 | 53.7 | 2/2 | 0/0 | 0/2 | 0 |
| coder-minicpm5-2b | 36.4 | 0.18 | 18.6 | 18.7 | 377.4 | 4479.7 | 2427.8 | 11.8 | 54.4 | 2/2 | 4/4 | 2/2 | 0 |
| tools-lfm3-1.7b | 35.5 | 0.32 | 25.9 | 26.0 | 603.9 | 4709.7 | 2192.5 | 12.1 | 54.9 | 2/2 | 4/4 | 2/2 | 0 |
| qwen3.8-4b-distill | 8.5 | 0.47 | 10.3 | 10.4 | 142.2 | 1882.0 | 5044.3 | 12.2 | 55.6 | 2/2 | 4/4 | 2/2 | 0 |
| spark-x2.6-4b | 9.0 | 0.41 | 10.1 | 10.2 | 139.8 | 2076.1 | 4816.2 | 12.0 | 55.7 | 2/2 | 4/4 | 2/2 | 0 |

## Modelli realmente serviti (verifica anti-fantasma)

L'id richiesto e il percorso del modello caricato nel server, misurati sulla prima risposta di ogni modello:

| id richiesto | modello servito da llama-server |
|---|---|
| `general-lfm25` | `/home/jetson/ai/models/lfm2.5-8b-a1b/LFM2.5-8B-A1B-UD-Q3_K_M.gguf` |
| `coder-minicpm5-2b` | `/home/jetson/ai/models/minicpm5-2b/MiniCPM5-2B-Q4_K_M.gguf` |
| `tools-lfm3-1.7b` | `/home/jetson/ai/models/lfm3-1.7b/LFM3-1.7B-Q4_K_M.gguf` |
| `qwen3.8-4b-distill` | `/home/jetson/ai/models/qwen3.8-4b-distill/Qwen3.8-4B-Q4_K_M.gguf` |
| `spark-x2.6-4b` | `/home/jetson/ai/models/spark/Spark-X2.6-4B-Q4_K_M.gguf` |

## Accuratezza del ragionamento

| Modello | Prove | Valore atteso trovato (1,95) | Risposte senza `content` |
|---|---|---|---|
| general-lfm25 | 2 | 2/2 | 2 |
| coder-minicpm5-2b | 2 | 2/2 | 1 |
| tools-lfm3-1.7b | 2 | 2/2 | 2 |
| qwen3.8-4b-distill | 2 | 2/2 | 0 |
| spark-x2.6-4b | 2 | 2/2 | 2 |

## Confronto fra i run eseguiti

| Run (UTC) | Prove per test | Modelli | `general-lfm25` round-trip tool | `coder-minicpm5-2b` | `tools-lfm3-1.7b` | swap General | swap Coder |
|---|---|---|---|---|---|---|---|
| 2026-11-24T17:26 | 3 | 3 | 1/3 | 3/3 | 3/3 | 9,7 s | 4,4 s |
| 2026-11-24T17:34 | 2 | 5 | 0/2 | 2/2 | 2/2 | 9,7 s | 36,4 s |
| **Totale prove** | 5 | 5 | **1/5** | **5/5** | **5/5** | 9,7 s | 4,4-36,4 s |

Artifact completi: `data/benchmarks/benchmark-2026-11-24T172622Z.json`,
`data/benchmarks/benchmark-2026-11-24T173449Z.json` (non versionati, contengono anche
le finestre RAM complete e gli excerpt delle risposte).

## Lettura dei risultati (fatti misurati, non decisioni)

1. **Tool calling realmente eseguito** (strumenti eseguiti dal benchmark, risultato rimandato
   al modello, risposta finale verificata contenere i valori 42 e 24):
   - `MiniCPM5-2B` (Coder): **5 prove su 5** con `finish_reason: tool_calls` nativo del server.
   - `LFM3-1.7B`: **5 prove su 5**, nativo del server.
   - `Qwen3.8-4B-Distill` e `Spark-X2.6-4B`: **2 prove su 2**, nativo del server.
   - `LFM2.5-8B-A1B` (General attuale): **1 prova su 5**. Quando fallisce, il modello consuma
     l'intero budget (`finish_reason: length`, 512 token) solo in `reasoning_content` e non
     emette alcuna chiamata. Il tool calling di General **non e' affidabile**.
   - In nessun caso e' stato necessario il parser XML di `core/toolcall.py`: le chiamate valide
     sono sempre arrivate come `tool_calls` OpenAI-compatibili dal server.
2. **Velocita'**: LFM3-1.7B 26,0 tok/s (prompt 604 tok/s) > LFM2.5-8B 23,5 tok/s (prompt 123
   tok/s) > MiniCPM5-2B 18,6 tok/s (prompt 377 tok/s) >> Qwen3.8-4B 10,3 e Spark-X2.6 10,1 tok/s.
   TTFT minimo osservato: MiniCPM5-2B 0,08 s, Qwen3.8-4B 0,16 s, LFM2.5 a modello caldo 0,18 s,
   LFM3-1.7B 0,22 s, Spark-X2.6 0,25 s.
3. **Costo di swap**: 9,7 s per LFM2.5-8B; 4,4-36,4 s per i modelli piccoli. La differenza non
   dipende dal modello ma dalla **page cache**: dopo uno scambio il file GGUF rilegge da disco
   (36 s), subito dopo un caricamento precedente e' caldo (4,4 s). Il preload all'avvio di
   `general-lfm25` e il `ttl: 600` dei modelli secondari sono dunque determinanti: senza
   preload ogni turno di chat su un modello diverso pagherebbe 30-36 s.
4. **RAM (Jetson, 7,4 GiB totali, Nomic residente ~463 MB)**: con LFM2.5 carico restano
   **1,73-1,75 GiB liberi** (RSS llama-server 5,20 GB sommando Nomic). Con MiniCPM5-2B
   4,48 GB liberi, con LFM3-1.7B 4,71 GB, con Qwen3.8-4B 1,88 GB, con Spark-X2.6 2,08 GB.
   Confermato: **LFM2.5 e un altro modello generativo non possono convivere**.
5. **Qualita' sul prompt aritmetico** (valore atteso 1,95 GiB): trovato in tutte le prove dei due
   run conservati (10/10 nel run da 5 modelli, 9/9 nel run da 3 modelli). In un run precedente,
   il cui artifact e' stato scartato per un bug di estrazione del codice, LFM2.5 non aveva riportato
   il valore in 1 prova su 3: l'accuratezza di General su questo tipo di domanda non e' costante.
   Coding: 19 prove su 19 con sintassi valida (`ast.parse`); in 1 prova su 19 MiniCPM5-2B ha
   cambiato il nome della funzione (`somma_quadrata` invece di `somma_quadrate`).
6. **`content` vuoto su modelli reasoning**: LFM2.5, LFM3-1.7B e Spark-X2.6 rispondono solo in
   `reasoning_content` (0 caratteri in `content` con 512 token di budget). MiniCPM5-2B e
   Qwen3.8-4B producono `content` pieno. Per il routing KOVARA questo e' un vincolo reale:
   un esperto reasoning richiede budget `max_tokens` piu' alto o la lettura di `reasoning_content`.
7. **Assorbimento e temperatura** (modalita' 15 W): picco 11,0-12,2 W (media 10,9-12,0 W),
   53,7-55,7 °C sul thermal zone piu' caldo. Nessun throttling osservato; **0 errori HTTP su 57
   richieste** complessive dei due run conservati.

## Limiti di questo benchmark (cosa NON e' misurato)

- La **qualita' semantica del codice** non e' eseguita: viene validata solo la sintassi con
  `ast.parse` (eseguire codice generato dai modelli su questo host non e' autorizzato).
- Contesti lunghi (LFM2.5 dichiara 32768 token) non sono stati provati: prompt reali ~150 token.
- Non e' misurata la concorrenza: un solo modello per volta, `max_concurrency: 1`.
- Tool calling su **2 strumenti semplici**: non copre chiamate parallele, argomenti complessi,
  errori di strumento o catene lunghe.
- Nomic (`llama-embed.service`, 8081) non e' stato misurato: servizio protetto, mai toccato.

## Decisione

La scelta di quale modello sia `General` **spetta all'operatore** (blocco reale n. 2 di
`STATO.md`). I dati sopra sono la base; nessuna scelta e' stata applicata a `config/experts.json`
o a `config/jetson/swap.yaml`.

## Note di lettura

- `tok/s server` viene dal campo `timings` di llama-server (solo generazione, senza HTTP); `tok/s client` include streaming e overhead HTTP.
- RSS e RAM sono misurati dall'esterno: l'RSS include anche il servizio embeddings sempre residente (~480 MB).
- I risultati non contengono una decisione: la scelta del modello General spetta all'operatore.
- `RAM lib. min` e `RSS max` si riferiscono alla batteria di test con il modello carico; l'RSS include anche il servizio embeddings residente.
- La finestra completa (unload + caricamento + test) e' nel file JSON in `resources_full_phase`.
- Assorbimento misurato dal sensore ina3221 (VDD_IN) sulla Jetson, senza sudo.

## Applicazione della decisione (2026-11-24, dopo il benchmark)

L'operatore ha scelto: **General = MiniCPM5-2B**, lo stesso modello dichiarato per il Coder.
Applicato in `config/experts.json` (`general.model_id`) e in `config/jetson/swap.yaml`
(preload su `coder-minicpm5-2b`, `general-lfm25` mantenuto dichiarato con `ttl: 600`).

Effetti misurati dopo l'applicazione (non dedotti dai numeri del benchmark):

| Cosa | Misura |
|---|---|
| Ricarico config llama-swap via SIGHUP | `general-lfm25 ready` -> `coder-minicpm5-2b ready` in ~10 s, servizio mai riavviato |
| RAM libera Jetson con il nuovo preload | **4262 MB** (era 1556 MB con LFM2.5 precaricato) |
| swap fra General e Coder | **inesistente**: stessa GGUF, stesso profilo |
| lock di host del ModelManager | mantenuto: un solo modello generativo servito per volta, quindi i task General e Coder si serializzano |
| swap verso Vision/OCR | ancora necessario (modelli diversi): costo gia' misurato 4,4-36,4 s |

Nuova misura emersa usando MiniCPM5-2B come General (stesso prompt, budget diversi):
`content` vuoto con risposta interamente in `reasoning_content` a `max_tokens` 200 e 400,
`content` pieno a 700 in 1 prova su 2. `chat_template_kwargs {"thinking": false}` senza effetto;
`/no_think` porta testo in `content` ma in spagnolo. Dettagli in `docs/MODELS.md`.

Conseguenza sul routing, dichiarata: `kind=code` sceglie **Coder** senza fallback (il modello e'
servito); la scelta fra Coder e General non cambia piu' il modello usato, cambia solo la
motivazione registrata nel task.
