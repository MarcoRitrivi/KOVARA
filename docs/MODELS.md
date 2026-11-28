# KOVARA — MODELS

## Registro esperti (stato reale, aggiornato al 2026-11-24)

| Esperto | Modello atteso | Stato | Verifica |
|---|---|---|---|
| KOVARA General | `MiniCPM5-2B-Q4_K_M.gguf` | **attivo su Jetson:8080 via llama-swap** (preload) — decisione operatore 2026-11-24 | `GET /running` → `coder-minicpm5-2b ready`; task reale `kind=general` completato con `model_served=/home/jetson/ai/models/minicpm5-2b/MiniCPM5-2B-Q4_K_M.gguf` |
| KOVARA Coder | `MiniCPM5-2B-Q4_K_M.gguf` (stesso modello di General) | **servito da llama-swap e verificato** | benchmark §21: tool_calls nativi + esecuzione reale, 5 prove su 5 |
| General alternativo (non attivo) | `LFM2.5-8B-A1B-UD-Q3_K_M.gguf` | dichiarato in llama-swap come `general-lfm25`, **non preload**, `ttl: 600` | benchmark §21: 23,5 tok/s, ctx 32768, swap 9,7 s, tool calling 1 prova su 5 |
| KOVARA Vision | `MiniCPM-V-4_7-1B-Q4_K_M.gguf` + mmproj f16 | **installato e verificato** (2026-11-24) | 4/4 attese su immagine reale, 4,34 s; profilo `vision-minicpm-v47` con `--image-max-tokens 1024` |
| KOVARA OCR | `MiniCPM-OCR-1_0-Q4_K_M.gguf` + mmproj f16 | **installato e verificato** (2026-11-24) | 2/2 attese (`KOVARA 42` trascritto esattamente), 2,59 s; profilo `ocr-minicpm10` |
| KOVARA Memory | `nomic-embed-text-v1.5.Q4_K_M.gguf` | **attivo** su Jetson:8081 (servizio protetto) | `/health` → `{"status":"ok"}`, `/embedding` restituisce vettori |

## Inventario reale dei modelli sulla Jetson (verificato via SSH)

| Cartella | File | Dimensione | Uso possibile |
|---|---|---|---|
| `embeddings/` | `nomic-embed-text-v1.5.Q4_K_M.gguf` | 84 MB | KOVARA Memory (servizio attivo su 8081) |
| `lfm2.5-8b-a1b/` | `LFM2.5-8B-A1B-UD-Q3_K_M.gguf` | 3,94 GB | General **alternativo**: dichiarato in llama-swap, non preload dal 2026-11-24 |
| `minicpm5-2b/` | `MiniCPM5-2B-Q4_K_M.gguf` | 1,56 GB | **KOVARA Coder e General** (preload dal 2026-11-24, ctx 8192) |
| `lfm3-1.7b/` | `LFM3-1.7B-Q4_K_M.gguf` | 1,10 GB | candidato leggero (coding generale?) |
| `qwen2.5-coder-7b/` | `qwen2.5-coder-7b-instruct-q4_k_m.gguf` | 4,68 GB | candidato Coder (peso elevato) |
| `qwen3.8-4b-distill/` | `Qwen3.8-4B-Q4_K_M.gguf` | 2,78 GB | candidato General alternativo |
| `spark/` | `Spark-X2.5-4B-Q4_K_M.gguf`, `Spark-X2.6-4B-Q4_K_M.gguf` | 2,60 / 3,54 GB | dichiarati nella config Pi, oggi non serviti |
| `minicpm-v-4.7-1b/` | `MiniCPM-V-4_7-1B-Q4_K_M.gguf` (672 MB) + `mmproj-model-f16-4x.gguf` (901 MB) | 1,57 GB | **KOVARA Vision** (scaricato 2026-11-24, sha256 verificato) |
| `minicpm-ocr-1.0/` | `MiniCPM-OCR-1_0-Q4_K_M.gguf` (529 MB) + `mmproj-model-f16-4x.gguf` (901 MB) | 1,43 GB | **KOVARA OCR** (scaricato 2026-11-24, sha256 verificato) |
| `gemma-4/` | `gemma-4-E2B-it-Q4_K_M.gguf`, `gemma-4-E4B-it_Q4_K_M.gguf` | 3,11 / 5,34 GB | non usati da KOVARA |
| `qwen3.5-4b/`, `qwen3.5-9b/`, `qwen3.8-9b/` | presenti | — | non usati da KOVARA |

Licenze dei modelli già presenti: **non verificate** una per una (dichiarato, non assunto).
Licenza MiniCPM5-2B: apache-2.0 (verificata via API Hugging Face prima del download).

## RAM reale sulla Jetson (misurata)

| Voce | Valore |
|---|---|
| RAM totale | 7,4 GiB |
| LFM2.5 in esecuzione (RSS) | **4,97 GB** |
| Nomic in esecuzione (RSS) | **480 MB** |
| Disponibile con entrambi attivi | **1,6 GiB** |
| Swap zram | 3,7 GiB (293 MiB usati) |
| Modalità NVPower | **15W** |

Conseguenza: nessun secondo modello generativo può essere caricato **insieme** a
LFM2.5. Servire il Coder richiede swap controllato di `lfm25.service`
(`llama-embed.service` resta intoccabile). Dal 2026-11-24 lo swap e' gestito da
`llama-swap`; RAM libera misurata durante il benchmark §21: 1,73 GB con LFM2.5 carico,
4,48 GB con MiniCPM5-2B, 4,71 GB con LFM3-1.7B.

### RAM misurata dopo il cambio di preload (2026-11-24, sera)

| Momento | `Mem: available` sulla Jetson |
|---|---|
| preload `general-lfm25` (LFM2.5 ctx 32768) | **1556 MB** |
| preload `coder-minicpm5-2b` (MiniCPM5-2B ctx 8192) | **4262 MB** |

Margine reale recuperato: ~2,7 GB. Il contesto del profilo e' stato alzato da 4096 a 8192
perche' lo stesso profilo serve anche i compiti di sintesi/chat: il KV cache aggiuntivo
(q4_0) non ha ridotto la RAM libera misurata.

## Limiti misurati del General attuale (MiniCPM5-2B, 2026-11-24 sera)

MiniCPM5-2B emette thinking. Con richieste lunghe puo' consumare tutto il budget dentro
`reasoning_content` e lasciare `content` vuoto. Stesso prompt (25 punti operativi), stesso
modello, budget diversi — misure reali su llama-swap:8080:

| `max_tokens` | `finish_reason` | `content` | `reasoning` |
|---|---|---|---|
| 200 | length | 0 caratteri | 757 |
| 400 | length | 0 caratteri (2 prove su 2) | 1566 / 1713 |
| 700 | length | 2259 caratteri in 1 prova su 2 | 479 / 3177 |
| 900 con prompt corto | stop | `rosso` / `blu` | presente ma non esclusivo |

Tentativi di disattivare il thinking (prove reali, stesso prompt, 400 token):

| Metodo | Effetto osservato |
|---|---|
| `chat_template_kwargs: {"thinking": false}` | **nessun effetto**: content 0, reasoning 1602 |
| `/no_think` nel messaggio system | content non vuoto (239 caratteri) ma **in spagnolo** e `finish_reason: length`: degradazione linguistica, non adottato |

Comportamento KOVARA: il task resta `completed` ma il Core **dichiara** il caso —
`result.degraded = "content_vuoto_budget_esaurito"` ed evento `task_completed_degraded`
(verificato sul Core reale con `scripts/smoke_test.py --max-tokens 200`).
Guida operativa: con General usare `max_tokens` >= 1500 per risposte articolate e leggere
sempre anche `reasoning`.

## Baseline benchmark misurata (LFM2.5-8B-A1B-UD-Q3_K_M, Jetson Orin Nano, 15W)

| Metrica | Valore |
|---|---|
| Generazione | 23.6 token/s |
| Prompt processing | 52-67 token/s |
| TTFT | ~0.21 s |
| Context reale (`/props`) | 32768 |
| Build server (fingerprint) | `b12010-d63fbfe79` |
| Task reale KOVARA | 64 token in 2805 ms; 200 token in ~5 s |
| Tool calling | **non prodotto**: `tool_calls = None`, solo `reasoning_content` |

Misurati con richieste `/completion` e tramite il Core (quindi comprensivi di HTTP e orchestratore).

## Benchmark comparativo §21 (2026-11-24, `scripts/benchmark_experts.py`)

| Modello | tok/s generazione | tok/s prompt (media) | TTFT min | swap/caricamento | RAM libera col modello carico |
|---|---|---|---|---|---|
| LFM3-1.7B | 26,0 | 604 | 0,22 s | 4,5 s (caldo) / 35,5 s (freddo) | 4,71 GB |
| LFM2.5-8B-A1B | 23,5 | 123 | 0,18 s | 9,7 s | 1,73-1,75 GB |
| MiniCPM5-2B | 18,6 | 377 | 0,08 s | 4,4 s (caldo) / 36,4 s (freddo) | 4,48-4,50 GB |
| Qwen3.8-4B-Distill | 10,3 | 142 | 0,16 s | 8,5 s | 1,88 GB |
| Spark-X2.6-4B | 10,1 | 140 | 0,25 s | 9,0 s | 2,08 GB |

Il tok/s prompt e' molto variabile (da ~16 a ~775) perche' include la elaborazione di prompt
brevi: usare i valori medi. Assorbimento 11,0-12,2 W di picco, temperatura 53,7-55,7 °C.

Report completo con tool calling eseguito, assorbimento e temperatura: `docs/BENCHMARK.md`.

## Vision e OCR: verificati e attivi (2026-11-24)

Download eseguito con `scripts/jetson_fetch_models.sh` (sha256 verificato) e prova reale con
immagine (`scripts/jetson_verify_vision_ocr.py`, llama-server temporaneo, poi terminato):

| Esperto | Profilo llama-swap | Esito prova reale | Tempo | RAM occupata |
|---|---|---|---|---|
| Vision (MiniCPM-V-4.7-1B Q4_K_M + mmproj f16) | `vision-minicpm-v47` | **4/4 attese**: cerchio rosso in alto a sinistra, quadrato blu in basso a destra, barra verde in basso a sinistra | 4,34 s | ~1,8 GB (da 5.541 a 3.736 MB liberi) |
| OCR (MiniCPM-OCR-1.0 Q4_K_M + mmproj f16) | `ocr-minicpm10` | **2/2 attese**: `KOVARA 42` trascritto esattamente | 2,59 s | ~1,56 GB |

End-to-end attraverso il Core (coda + router + gate, `scripts/verify_vision_ocr_core.py`):
Vision completato in 40,35 s (comprende lo swap General→Vision), OCR in 7,33 s. Il primo task
verso un modello non caricato paga lo swap: `timeout_s: 240` in `config/experts.json`.

Vincolo misurato, non opzionale: **`--image-max-tokens 1024`** nel profilo Vision. Senza,
llama-server sotto-campiona l'immagine (304 prompt token per 320x240) e la risposta diventa
imprecisa (2/4 attese, parole inventate, posizioni sbagliate). Con 1024: 4/4 e posizioni corrette.
OCR non dipende dal flag (291 prompt token in entrambi i casi: risoluzione interna fissa).

Architettura: i metadati HF indicano `qwen35`; llama.cpp sulla Jetson carica entrambi i GGUF con
`--mmproj` e serve richieste multimodali OpenAI (`image_url` con data URL). Il dubbio di
supporto registrato in precedenza e' risolto con prova reale.

## Candidati verificati su Hugging Face (solo metadati, nessun download)

| Repo | File scelto | Dimensione | Licenza | arch | ctx dichiarato |
|---|---|---|---|---|---|
| `openbmb/MiniCPM5-2B-GGUF` | `MiniCPM5-2B-Q4_K_M.gguf` | 1.561.318.368 B (1,56 GB) | apache-2.0 | `llama` | 131072 |
| `openbmb/MiniCPM-V-4.7-1B-gguf` | `MiniCPM-V-4_7-1B-Q4_K_M.gguf` | 672.003.680 B | apache-2.0 | `qwen35` | 262144 |
| `openbmb/MiniCPM-V-4.7-1B-gguf` | `mmproj-model-f16-4x.gguf` | 901.033.888 B | apache-2.0 | — | necessario per immagini |
| `openbmb/MiniCPM-OCR-1.0-gguf` | `MiniCPM-OCR-1_0-Q4_K_M.gguf` | 529.106.816 B | apache-2.0 | `qwen35` | 262144 |
| `openbmb/MiniCPM-OCR-1.0-gguf` | `mmproj-model-f16-4x.gguf` | 901.017.536 B | apache-2.0 | — | necessario per immagini |

Nota sul naming reale: i repository GGUF sono `MiniCPM-V-4.7-1B-gguf` e
`MiniCPM-OCR-1.0-gguf` (minuscole), non esattamente i nomi scritti nel master plan.

## Tool calling: cosa è vero e cosa no (misurato 2026-11-24)

Misura reale con `scripts/benchmark_experts.py` (prompt fissi, 2-3 prove per modello, strumenti
eseguiti dal benchmark e risultato rimandato al modello, risposta finale verificata):

| Modello | `tool_calls` nativi del server | Round-trip verificato |
|---|---|---|
| MiniCPM5-2B (Coder) | si, sempre | **5 prove su 5** |
| LFM3-1.7B | si, sempre | **5 prove su 5** |
| Qwen3.8-4B-Distill | si | 2 prove su 2 |
| Spark-X2.6-4B | si | 2 prove su 2 |
| LFM2.5-8B-A1B (General) | **occasionalmente** | **1 prova su 5** |

- Il parser di `core/toolcall.py` non e' servito: quando il modello emette chiamate, arrivano gia'
  come `tool_calls` OpenAI-compatibili (`finish_reason: tool_calls`). Resta utile come fallback.
- Il limite di LFM2.5 e' del modello, non del server: nelle prove fallite ha esaurito i 512 token
  in `reasoning_content` (`finish_reason: length`) senza emettere chiamate.
- Dettagli completi, RAM, assorbimento e limiti del test: `docs/BENCHMARK.md`.

## Percorsi di installazione sulla Jetson (struttura esistente da rispettare)

Struttura reale osservata: `/home/jetson/ai/models/lfm2.5-8b-a1b/<gguf>` e
`/home/jetson/ai/models/embeddings/<gguf>`. Ogni nuovo esperto va in una
sottocartella dedicata con lo stesso schema:

| Esperto | Percorso previsto |
|---|---|
| Coder | `/home/jetson/ai/models/minicpm5-2b/MiniCPM5-2B-Q4_K_M.gguf` — **presente** |
| Vision | `/home/jetson/ai/models/minicpm-v-4.7-1b/MiniCPM-V-4_7-1B-Q4_K_M.gguf` + `mmproj-model-f16-4x.gguf` (non scaricato) |
| OCR | `/home/jetson/ai/models/minicpm-ocr-1.0/MiniCPM-OCR-1_0-Q4_K_M.gguf` + `mmproj-model-f16-4x.gguf` (non scaricato) |

Script preparato (non eseguito, richiede SSH autorizzato):
`scripts/jetson_prepare_expert.sh` — verifica RAM/spazio, download con resume,
controllo dimensione esatta, `mv -n` (nessuna sovrascrittura), stampa sha256 da
registrare qui. Non avvia né modifica alcun servizio.

## Versionamento e rollback dei modelli

Regola applicata: nessuna sostituzione automatica, nessuna cancellazione.
Per ogni futuro esperto registrare in `config/experts.json`:
`model_id`, `installed`, `notes` (licenza, dimensione, data), e Keep-A-Backup:
il modello precedente resta su disco. `LFM2.5-8B-A1B-UD-Q3_K_M.gguf` è
marcato come da preservare.

## Modelli dichiarati nella configurazione Pi e non serviti

`~/.pi/agent/models.json` (non modificato) dichiara anche `Spark-X2.6-4B-Q4_K_M.gguf`
e `qwen3.8-4b-distill` sul provider `jetson`. Il server 8080 **non li serve**:
qualsiasi id richiesto viene ignorato e la risposta arriva da LFM2.5.
Informazione utile: quei modelli oggi non sono utilizzabili, e il file di
configurazione Pi non va toccato senza autorizzazione.
