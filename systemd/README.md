# Unit systemd KOVARA: dove vanno installate

Mappatura verificata il 2026-11-28 con `systemctl is-active`, `ss -ltnp` e confronto
sha256 tra questa cartella e i file installati sui nodi.

| unit nel repo | nodo | path installato | hash vs installato | stato reale |
|---|---|---|---|---|
| `kovara-core.service` | marco-raspPy (192.168.1.16) | `/etc/systemd/system/kovara-core.service` | identico (`9ca25786…`) | active |
| `jetson-llama-swap.service` | Jetson (192.168.1.24) | `/etc/systemd/system/llama-swap.service` | identico (`cf79419a…`) | active (ascolta `0.0.0.0:8080`) |
| `jetson-sd-server.service` | Jetson | `/etc/systemd/system/jetson-sd-server.service` | identico (`e40262d9…`) | active (ascolta `0.0.0.0:8083`) |
| `kovara-flux-shim.service` | Jetson | `~/.config/systemd/user/kovara-flux-shim.service` (unit **user**) | identico (`f38ce6c5…`) | active + enabled (ascolta `0.0.0.0:8084`) |
| `llama-embed.service` | Jetson | `/etc/systemd/system/llama-embed.service` | identico (`06afd6c4…`) | active (`--port 8081`, modello embeddings nomic) |
| `llama-gemma.service` | Jetson | `/etc/systemd/system/llama-gemma.service` | identico (`1d62141c…`) | **inactive** (`--port 8080`) |

## Note

- `jetson-llama-swap.service` viene installato sulla Jetson con nome **`llama-swap.service`**:
  contenuto identico, nome diverso. `scripts/jetson_migrate_to_llama_swap.sh` non legge
  questa cartella: usa `UNIT_SRC=/home/jetson/ai/llama-swap/llama-swap.service` e scrive
  `/etc/systemd/system/llama-swap.service`. Quindi prima della migrazione questo file va
  copiato a mano sulla Jetson (`scp systemd/jetson-llama-swap.service jetson@192.168.1.24:/home/jetson/ai/llama-swap/llama-swap.service`);
  senza quella copia la migrazione si ferma con "unit file non copiato". Nessuno script
  esistente fa gia' questa copia (verificato con grep su `scripts/`).
- `scripts/install_systemd.sh` installa **solo** `kovara-core.service` (Raspberry);
  le unit della Jetson sono gestite dagli script `jetson_install_*.sh`.
- `llama-gemma.service` dichiara `--port 8080`, la stessa porta di llama-swap: oggi non da
  conflitto perche' la unit e' inactive e nessun esperto in `config/experts.json` la usa.
  Non avviarla senza spostarla su un'altra porta.
- Porta 8082 (TLS, `kovara-core.service`) e 8084 (`kovara-flux-shim.service`) sono esposte
  su LAN senza API key, stessa esposizione di llama-swap. Le chiavi restano in `data/`,
  che non entra in git.
- `kovara-flux-shim.service` e' una unit **user**: si gestisce con `systemctl --user`
  (le varianti `--now`, `disable` sono in `docs/FLUX_IMAGE.md`).
