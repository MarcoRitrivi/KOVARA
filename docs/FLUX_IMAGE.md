# Esperto image su FLUX.2 (shim one-shot)

Applicato il 2026-11-28. L'esperto `image` non usa piu' `sd-server` con SD1.5 su 8083:
punta a uno shim su porta **8084** che genera con **FLUX.2 [klein] 4B Q4_0**.

## Perche' uno shim e non sd-server residente

Misurato sulla Jetson (Orin, 7.6 GB) con `sd-server --diffusion-model flux-2-klein-4b-Q4_0.gguf`:

| condizione | esito reale |
|---|---|
| 1a generazione, LLM preload scaricato | OK (`MemAvailable` 4,4-4,9 GB prima della chiamata) |
| 2a generazione nello stesso processo | OK con `--backend te=cpu`, fallita con `--offload-to-cpu` |
| 3a generazione consecutiva | **fallita**: `RAM graph capacity exceeded` / `prompt encoding failed`, `MemAvailable` 1992 MB |
| con preload LLM residente | **fallita subito**: `MemAvailable` 310 MB |
| RSS del processo dopo una generazione | 4,1-5,3 GB trattenuti; `--weight-residency-ttl 30` non basta |

Lo shim lancia `sd-cli` come **processo nuovo per ogni task**: la memoria viene liberata tra un
task e l'altro e le generazioni consecutive riescono.

## Componenti

| pezzo | dove |
|---|---|
| shim | `/home/jetson/ai/flux_shim.py` (sorgente versionato: `scripts/jetson_flux_shim.py`) |
| unita' systemd | **user** `kovara-flux-shim.service` su `jetson` (`~/.config/systemd/system/`, link in `~/.config/systemd/user/`), `enabled`, `Restart=on-failure`; `loginctl enable-linger jetson` = `Linger=yes` (persiste al boot) |
| pesi | `models/diffusion_models/flux-2-klein-4b-Q4_0.gguf` (2.460.378.560), `models/text_encoders/Qwen3-4B-Q2_K.gguf` (1.669.500.192), `models/vae/flux2-vae-bfl.safetensors` (168.120.878) + `flux2-vae.safetensors` (336.211.292) |
| config Core | `config/experts.json`: `base_url = http://192.168.1.24:8084`, `model_id = sd-cpp-local` (l'id dichiarato resta quello) |

Lo shim risponde a `GET /health`, `GET /v1/models`, `GET /sdcpp/v1/models/status` e
`POST /sdapi/v1/txt2img` (la stessa API che usa `core/experts.py`).

## Policy RAM

- `swap.yaml`: `preload: []` e `ttl: 300` su `coder-minicpm5-2b` (repo: `config/jetson/swap.yaml`).
  Applicato anche sul file deployato, con backup `swap.yaml.bak-flux-2026-11-28` e `kill -HUP` a
  llama-swap (`configuration reloaded` nel log).
- Lo shim, se `MemAvailable < 4000 MB`, termina con SIGTERM i `llama-server` figli di
  llama-swap. **`llama-embed` non viene toccato** (figlio di systemd, non di llama-swap).
  Se dopo lo scarico la RAM non basta, risponde `HTTP 503` con il motivo nel corpo.
- `batch_size > 1` e' reso come N esecuzioni **sequenziali** di `sd-cli` (il picco non regge un
  batch interno).

## Tempi e qualita' misurati (512x512, seed 42)

| param | durata | nota |
|---|---|---|
| `steps 4, cfg 1.0` (ricetta FLUX) | 70-75 s | scheda riconoscibile: PCB, header di pin, connettore USB, chip |
| `steps 20, cfg 6.0` (default del Core) | 180 s | qualita' paragonabile, 2,5 volte piu' lenta |

Confronto con SD1.5 Q4_0 sulla stessa macchina: SD1.5 non rende una Arduino riconoscibile
(test: 6 batch, tutti scartati) mentre FLUX.2 si.

## Default di sampling

Conviene `steps 4` / `cfg 1.0`. I default in `core/config.py` restano `20` / `6.0`; i campi si
sovrascrivono con le env `KOVARA_IMAGE_GEN_DEFAULT_*` (pydantic-settings, `env_prefix="KOVARA_"`,
`env_file=config/.env.local`). Verifica reale fatta sul Core senza toccare il servizio:

```
$ .venv/bin/python -c "from core.config import Settings; s=Settings(); print(s.image_gen_default_steps, s.image_gen_default_cfg)"
20 6.0
$ KOVARA_IMAGE_GEN_DEFAULT_STEPS=4 KOVARA_IMAGE_GEN_DEFAULT_CFG=1.0 .venv/bin/python -c "...stessa riga..."
4 1.0
```

Per renderli permanenti (una delle due, poi `sudo systemctl restart kovara-core.service`):

```bash
# opzione A: drop-in systemd (non tocca nessun file di credenziali)
sudo systemctl edit kovara-core.service
#   [Service]
#   Environment=KOVARA_IMAGE_GEN_DEFAULT_STEPS=4
#   Environment=KOVARA_IMAGE_GEN_DEFAULT_CFG=1.0

# opzione B: config/.env.local (file che oggi NON esiste: verrebbe creato)
printf '%s\n' 'KOVARA_IMAGE_GEN_DEFAULT_STEPS=4' 'KOVARA_IMAGE_GEN_DEFAULT_CFG=1.0' >> ~/KOVARA/config/.env.local
```

Senza queste env lo shim riceve comunque `steps=20 cfg=6.0` e genera (180 s): lo shim onora i
parametri ricevuti, non li sovrascrive.

## Rollback

```bash
cp ~/KOVARA/config/experts.json.bak-flux-2026-11-28 ~/KOVARA/config/experts.json
sudo systemctl restart kovara-core.service          # torna a sd-server 8083 (SD1.5), mai fermato

cp /home/jetson/ai/llama-swap/swap.yaml.bak-flux-2026-11-28 /home/jetson/ai/llama-swap/swap.yaml
kill -HUP $(systemctl show -p MainPID --value llama-swap.service)   # ripristina il preload LLM
systemctl --user disable --now kovara-flux-shim.service             # spegne lo shim
```
