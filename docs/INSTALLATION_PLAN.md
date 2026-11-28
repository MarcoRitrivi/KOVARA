# KOVARA — PIANO DI INSTALLAZIONE (dopo FASE ZERO)

Piano concreto derivato dai dati di `AUDIT_REPORT.md`. Non è ancora applicato
nelle parti che richiedono autorizzazione.

## 1. Host del Core

**Scelta proposta:** questo host (`marco-raspPy`, 192.168.1.16), directory `/home/marco/KOVARA`, venv dedicato `~/KOVARA/.venv` (non condivide `~/myvenv3119`, che alimenta il servizio RAG attivo).

Vincolo reale da non ignorare: **905 MiB di RAM**, ~400-440 MiB liberi a Pi Agent + RAG già attivi, 8.2 GB liberi su disco, nessuna GPU utilizzabile.

Conseguenze accettabili: Core FastAPI (~45-60 MiB) sostenibile. Dashboard Django + Chart.js + WebSocket **non** avviabile insieme a Pi e RAG senza rischio. Ogni indicizzazione embedding pesante va rinviata o spostata di host.

## 2. Porte

| Porta | Uso | Stato |
|---|---|---|
| 8080 (Jetson) | llama.cpp LFM2.5 | attivo, protetto |
| 8081 (Jetson) | Nomic embeddings | attivo, **protetto** |
| 8090 (locale) | myLLMWiki RAG | attivo, non toccare |
| **8082 (locale)** | KOVARA Core | usato, bind `127.0.0.1` |
| 8083 (locale, futuro) | dashboard Django | non assegnata, non usata |

Nessuna porta esposta su Internet. Nessun port forwarding.

## 3. Dipendenze

`requirements.txt` installato in `.venv`: fastapi 0.165.0, uvicorn 0.54.0, httpx 0.28.1, aiosqlite 0.22.1, psutil 7.2.2, pydantic 2.14.4, pydantic-settings 2.16.3, pytest 9.2.0, pytest-asyncio 1.5.0, websockets 17.4.
PyPI raggiungibile (HTTP 200 verificato). Nessun pacchetto installato globalmente.

## 4. Servizi systemd (richiede autorizzazione)

Modello pronto in `systemd/kovara-core.service`. Installazione **non eseguita**: `sudo` richiede password su questo host.
Requisiti rispettati dal modello: nessuna dipendenza che possa ritardare o bloccare Nomic; `Restart=on-failure`; `MemoryMax=700M`; bind locale.

## 5. Esperti e modelli

Stato attuale (verificato via HTTP): sulla Jetson è caricato **solo** `LFM2.5-8B-A1B-UD-Q3_K_M.gguf` (n_ctx 32768, ~23.6 tok/s, TTFT ~0.2 s).

Fase 3 proposta, un modello per volta, solo dopo autorizzazione al download:

| Ordine | Esperto | File | Peso | Licenza | Rischio principale |
|---|---|---|---|---|---|
| 1 | Coder | `MiniCPM5-2B-Q4_K_M.gguf` | 1,56 GB | apache-2.0 | arch `llama`: compatibile; tool calling XML da verificare sul server |
| 2 | General | già presente | — | da registrare | preservare il file esistente |
| 3 | Vision | `MiniCPM-V-4_7-1B-Q4_K_M.gguf` + `mmproj-model-f16-4x.gguf` | 0,67 + 0,90 GB | apache-2.0 | arch `qwen35`: supporto llama.cpp e mmproj da verificare |
| 4 | OCR | `MiniCPM-OCR-1_0-Q4_K_M.gguf` + mmproj | 0,53 + 0,90 GB | apache-2.0 | come Vision |

Nessun download eseguito. Nessuna sostituzione di modelli attivi.

## 6. Prerequisiti bloccanti e decisioni prese

Decisioni registrate il 2026-11-24:

1. **Host del Core: questo Raspberry Pi** (`/home/marco/KOVARA`). Dashboard,
   indicizzazione pesante e benchmark pesanti restano rinviati o collocati altrove.
2. **Download esperto Coder autorizzato**, ma eseguibile solo quando l'accesso
   SSH sulla Jetson sarà attivo, e **nella struttura esistente**:
   `/home/jetson/ai/models/minicpm5-2b/MiniCPM5-2B-Q4_K_M.gguf`
   (stesso schema di `lfm2.5-8b-a1b/` e `embeddings/`). Script preparato:
   `scripts/jetson_prepare_expert.sh` (**non ancora eseguito né testato**).
3. **Accesso SSH Jetson**: l'utente fornirà autorizzazione. La chiave pubblica
   del coordinatore è `~/.ssh/id_ed25519.pub` (fingerprint
   `SHA256:i6yLUryNfJLzir/CpwB7eXQkuYhtSHIT5Am2wXyfoG4`): va aggiunta in
   `authorized_keys` sulla Jetson (oppure fornire altro canale autorizzato).
4. **Unità systemd: non installata.** Il Core gira con uvicorn avviato a mano.
   Decisione rinviata all'utente (vedi §9).

Prerequisiti ancora aperti:

1. **SSH sulla Jetson** (`jetson@192.168.1.24`): oggi `Permission denied`. Senza
   di esso non si può: audit hardware/software, misura RAM libera, installazione
   modelli, gestione llama-server, misura temperatura.
2. **Autorizzazione a modificare i servizi llama-server** (secondo server o swap).
3. **sudo su questo host** per l'unità systemd.

## 9. uvicorn e systemd: a cosa serve cosa

- **FastAPI** è il framework dell'API; **uvicorn** è il server ASGI che la esegue:
  senza uvicorn (o equivalente) il Core non ascolta su nessuna porta. Non è un
  componente opzionale né un servizio esterno: è il modo normale di avviare FastAPI.
- **systemd** non serve a far funzionare il Core: serve solo a
  avviarlo automaticamente al boot, riavviarlo se muore, e raccoglierne i log nel
  journal. Oggi il Core è avviato a mano con `scripts/run_core.sh`.
- Ipotesi possibili:
  1. **solo manuale** (stato attuale): nessun tocco di sistema, il Core non
     sopravvive a un riavvio dell'host;
  2. **unità systemd** (modello già scritto in `systemd/kovara-core.service`):
     avvio automatico, `Restart=on-failure`, `MemoryMax=700M`; richiede `sudo`;
  3. **senza servizio** e Core usato solo durante le sessioni di lavoro.

La scelta 2 è reversibile (`sudo rm /etc/systemd/system/kovara-core.service` +
`sudo systemctl daemon-reload`) e non crea dipendenze che possano ritardare Nomic.

## 7. Incompatibilità rilevate e alternative

| Problema | Alternativa praticabile |
|---|---|
| Tool calling non emesso da llama-server+LFM2.5 | adapter XML→strutturato (già scritto e testato) + modello candidato con parser llama.cpp (`--chat-template`/`--parser` della build installata da verificare) |
| Un solo modello servito | llama-swap (da valutare) **oppure** più llama-server su porte separate con capacità RAM verificata |
| 1 GB di RAM sul coordinatore | Core headless senza dashboard; dashboard su altro host o servita statica |
| 8.2 GB di disco | nessun download > 2 GB senza pulizia autorizzata; modelli solo sulla Jetson |
| Nessun canale di misura Jetson | probe HTTP + (se autorizzato) exporter di metriche via SSH; mai metriche inventate |

## 8. Sequenza operativa proposta

1. FASE 1 completata (fatta): Core, coda, eventi, DB, risorse, sicurezza, extension.
2. FASE 2: Model Manager reale sulla Jetson (richiede SSH autorizzato) + benchmark LFM2.5 documentati.
3. FASE 3: Coder → verifica tool calling reale (esecuzione di uno strumento Pi) → General → Vision → OCR.
4. FASE 4: memoria ibrida (Nomic via HTTP + FTS5 locale), chunking per tipo di documento, git per i documenti.
5. FASE 5: dashboard Django (solo se l'host lo consente) con WebSocket verso l'EventBus.
6. FASE 6: hardening, test di carico/riavvio/rollback, backup su GMKtec.
