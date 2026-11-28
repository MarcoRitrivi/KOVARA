# KOVARA

**Un core, tante menti.** Un Core FastAPI su un Raspberry Pi che smista i task a sette esperti
locali su una Jetson Orin, con memoria ibrida (Nomic + SQLite FTS5) e un agente Pi sopra.

**Pagina completa (IT/EN, con le clip generate da KOVARA):**
<https://marcoitrivi.github.io/KOVARA/> — vive nel branch `gh-pages`, che si vede qui:
<https://github.com/MarcoRitrivi/KOVARA/tree/gh-pages>.
Va abilitata una sola volta: GitHub → *Settings* → *Pages* → Source: **`gh-pages`** / **`/(root)`**.
Anteprima locale: `git worktree add ../kovara-sito gh-pages && (cd ../kovara-sito && python3 -m http.server 8100 --bind 127.0.0.1)`.

## Cosa c'è dentro

| Livello | Dove | Verifica |
|---|---|---|
| Core FastAPI + coda asyncio persistente + event bus + router con fallback + resource monitor | `core/` | servizio `kovara-core.service` attivo su `https://0.0.0.0:8082` (TLS autoprodotto LAN) |
| Dashboard Command Center in-process (WebSocket `wss`, sessioni JWT) | `core/dashboard.py`, `core/static/dashboard.html` | `scripts/verify_dashboard.py` |
| 7 esperti: `general`, `coder`, `vision`, `ocr`, `webreader`, `memory`, `image` | `config/experts.json` | `kovara_model_status` → tutti `healthy=true`, `installed=true` |
| Experti testi e vision su llama-swap | Jetson `:8080` | llama-swap attivo, 8 profili modello |
| Embeddings Nomic | Jetson `:8081` (`llama-embed.service`) | llama-server attivo |
| Image: FLUX.2 klein 4B via shim one-shot (`sd-cli`) | Jetson `:8084` (`kovara-flux-shim.service`) | `kind=image` genera PNG in `data/gen-images/` |
| Image fallback: SD1.5 su stable-diffusion.cpp | Jetson `:8083` (`jetson-sd-server.service`) | attivo |
| Memoria ibrida: Nomic (semantico) + FTS5 (esatto) con fuse reciproco | `core/memory.py` | ricerca reale su documenti indicizzati |
| Livello agente: estensione Pi (8 tool KOVARA) | `extension/kovara-extension/index.ts` | estensione caricata nel nodo Pi |

## Numeri verificati su questo stato del codice

- suite pytest: **146 passed** (eseguita due volte: su questo nodo e sul nodo Core con il suo `.venv`)
- 114 file versionati; `data/` (DB, chiavi, TLS, sessioni) **non** entra in git
- tempi dichiarati in `config/experts.json`: FLUX 512×512 4 passi = 71-75 s, 20 passi = 180 s;
  SD1.5 via Core 512×512 20 passi = 28-31 s (era 1010 s su CPU prima del build CUDA)
- costo di RAM dichiarato e applicato: preload LLM rimosso da `swap.yaml` + `ttl: 300` per
  lasciare ~4,5 GB liberi a FLUX.2 klein su Orin da 7,6 GB

## Documenti

| documento | contenuto |
|---|---|
| [`STATO.md`](STATO.md) | cronaca con esiti, criteri chiusi e limiti accettati |
| [`docs/STATUS.md`](docs/STATUS.md) | il README precedente: componente per componente, con le verifiche |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · [`docs/MODELS.md`](docs/MODELS.md) · [`docs/BENCHMARK.md`](docs/BENCHMARK.md) | architettura, modelli, benchmark |
| [`docs/INSTALLATION.md`](docs/INSTALLATION.md) · [`docs/OPERATIONS.md`](docs/OPERATIONS.md) · [`docs/ROLLBACK.md`](docs/ROLLBACK.md) | installazione, gestione, rollback |
| [`docs/REMOTE_PI_NODE.md`](docs/REMOTE_PI_NODE.md) · [`docs/FLUX_IMAGE.md`](docs/FLUX_IMAGE.md) | nodo Pi e trasporto, esperto immagine |
| [`systemd/README.md`](systemd/README.md) | ogni unit systemd, su quale nodo va installata e il suo stato reale |
| [`docs/CHANGELOG.md`](docs/CHANGELOG.md) | cronologia delle modifiche |

## Nodi

| nodo | ruolo |
|---|---|
| Raspberry Pi 4 (192.168.1.16) | esegue il Core: `kovara-core.service` su `:8082` |
| Jetson Orin (192.168.1.24) | esegue gli esperti: llama-swap, embeddings, sd-server, shim FLUX |
| nodo di sviluppo (192.168.1.23) | Pi con l'estensione KOVARA; qui nasce il codice |

## Avvio

Installazione e avvio passo per passo: [`docs/INSTALLATION.md`](docs/INSTALLATION.md).
Deploy del codice dal nodo di sviluppo al nodo Core: `bash scripts/deploy_core.sh --diff` (confronto)
o `--deploy` (backup remoto + rsync + pytest remoto).

## Tooling di pubblicazione

`scripts/publish_github.sh` (push con controllo del remoto) e `scripts/setup_git_credentials.sh`
(credenziali inserite senza eco). Il sito sta nel branch `gh-pages`: il materiale di lavorazione
delle clip (`build/raw`, `build/raw-src`, 19 MB di frame intermedi) resta su questo nodo perche'
`index.html` non lo richiama.
