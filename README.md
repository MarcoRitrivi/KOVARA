# KOVARA — One core, many minds

![The coordinator node at night, the road the requests travel](assets/img/hero-trail.jpg)

**KOVARA** is a local orchestration core for AI experts on a home LAN: a Raspberry Pi
orchestrates, a Jetson Orin Nano infers, a Pi Agent session decides. No cloud, no
internet exposure, no hosted API.

This README is the English text of the published site
(<https://marcoritrivi.github.io/KOVARA/>), generated verbatim from `index.html` by
`scripts/make_readme_from_site.py` (the page is bilingual IT/EN through `data-it` /
`data-en`, so nothing here is a second, hand-written version of the same story).
The project's operational record — status, closing checks, Italian documentation —
is in [docs/STATUS.md](docs/STATUS.md).

About the test count: **146 pytest** is the run on this branch (2026-11-28, `exit 0`,
1 m 10 s). The published page and the 2026-11-26 row of [docs/MEASURED.md](docs/MEASURED.md)
record 137 tests, before the tests added afterwards. Both rows are kept: a measurement
is not rewritten, it is superseded.

## In brief

Four lines, each with a verification command in [docs/MEASURED.md](docs/MEASURED.md).

- 4 nodes on the LAN
- single FastAPI process, 65 MB RSS, 949 MB node
- 8 llama-swap profiles, 146 pytest tests
- tool calling 5 out of 5, swap 4.4 s warm / 36.4 s cold

## Why it matters to people who run local AI

### Real hardware, not a datacenter benchmark

949 MB of RAM on the orchestrating node, 7.4 GiB on the inferring one. The design choices come from measurements taken on these two machines: RAM admission threshold, single-model swap, one worker per host.

### One model at a time: swapping is design, not a flaw

llama-swap loads the requested model and unloads the other. Measured: 4.4 s warm, 36.4 s cold, with `ttl` and preload deciding what you pay. Two generative models cannot coexist: the Core knows it and says so.

### Honesty as a feature

The Model Manager verifies *which model was actually served* (`/v1/models` + `/running` + the `model` field of the answer) and fails the task instead of attributing it to the wrong expert. `installed: false` blocks ghost models.

## Architecture

Four nodes, all at home: a GMKtec running the coordinator's brain, a laptop running the agent, a Raspberry doing the orchestration, a Jetson doing the inference. No internet exposure. Full detail in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

### The coordinator's brain

- 64 GB RAM (68 GB in the master plan)
- :8080 **Strata service** (API key, LAN)
- qwen3.8-flash-next-iq3_xxs
- 204,800 token context, image input active
- it is the model that wrote this page

### The agent

- Pi Agent 1.6.1 + kovara-extension
- 6 kovara_* tools to the Core
- chooses, decides, **executes** the tool calls
- 1.9 GiB RAM: enough to orchestrate
- the Core does **not** run shells or touch files

### KOVARA Core

- FastAPI · uvicorn · **1 process**
- https://0.0.0.0:8082 (self-signed TLS)
- Router SMART · SmartQueue · EventBus
- ModelManager · ResourceMonitor · Metrics
- SQLite WAL (queue, events, memory, series)
- Live dashboard served by the Core (WS)
- 949 MB RAM · Core ~65 MB RSS
- systemd: active + enabled

### The experts

- :8080 llama-swap v275 — 8 GGUF profiles (`/v1/models`)
- :8081 llama.cpp + Nomic embed v1.5 (guarded)
- :8083 sd-server (stable-diffusion.cpp SD1.5, CUDA) — fallback
- :8084 flux shim (FLUX.2 [klein] 4B Q4_0, sd-cli one-shot)
- llama.cpp d63fbfe79 · SD.cpp 00a944f
- Ubuntu 22.04.5 · L4T R36.5.0 · aarch64
- 10-12 W peak, 53.7-55.7 °C
- 233 GB NVMe, 18 model folders (GGUF, text encoders, VAE)

### The dashboard

- https://192.168.1.16:8082/ → Sign in
- API key → JWT session (ttl 900 s)
- WSS · auth in the first frame
- 11 panels, Chart.js served locally

```
  Pi Agent 1.6.1  (laptop 1.9 GiB)              Browser on the LAN
        |  kovara-extension, 6 tools                |  HTTPS + WSS
        v                                           v
  KOVARA Core  -- FastAPI :8082, self-signed TLS, SQLite WAL, 1 process
  |-- Router SMART  --> ModelManager (gate) --> ResourceMonitor
  |-- SmartQueue (asyncio + SQLite, 1 worker per host)
  |-- EventBus  --> DashboardHub (live WS, auth in the first frame)
  |-- MetricsCollector (1 sample / 10 s, 24 h retention)
  '-- ExpertClient --v http://192.168.1.24:8080  llama-swap v275  (8 profiles)
                     +-> http://192.168.1.24:8081  Nomic embeddings (guarded)
                     +-> http://192.168.1.24:8084  flux shim (FLUX.2 klein 4B)
                     '--> http://192.168.1.24:8083  sd-server SD1.5 (fallback)

  The mind coordinating all this is NOT in the cloud:
  http://192.168.1.22:8080/v1  (GMKtec EVO-X2 Pro, 64 GB, Strata service)
      qwen3.8-flash-next-iq3_xxs -- 204,800 token context -- image input
```

```
Pi Agent (1.9 GiB)       LAN browser
       \                /
        v              v
   KOVARA Core :8082
   FastAPI · TLS · SQLite WAL
   1 process, 1 worker per host
       |
       +-- Router SMART
       +-- ModelManager (gate)
       +-- ResourceMonitor
       +-- SmartQueue (asyncio)
       +-- EventBus -> DashboardHub
       +-- MetricsCollector (10 s)
       v   192.168.1.24 (Jetson)
   llama-swap :8080 (8 profiles)
   Nomic embed  :8081
   flux shim    :8084
   sd-server    :8083 (fallback)
       |
   192.168.1.22:8080 Strata
   qwen3.8-flash  204,800 tokens
```

### How a task flows

- **POST /tasks** with an API key → SmartQueue, SQLite row `status=queued`, event `task_created`.
- The asyncio worker claims the task (`claim_next_task`, compare-and-swap: no double ownership).
- **Router.select(kind)** builds the candidate chain and writes its reasoning on the task.
- **ModelManager.admit()**: probe `/health`, `/v1/models` (servable), `/running` (loaded), RAM/disk thresholds, per-host lock.
- **ExpertClient.chat** → `/v1/chat/completions` (with `tools` if the task has them). For the image expert: `POST /sdapi/v1/txt2img`.
- Post-answer check: the returned `model` field must match the expected expert, otherwise `model_mismatch` and the task fails.
- Tool calls are **not** executed by the Core: they come back as a proposal and the coordinator applies them. Outcome `completed`/`failed`, event, metrics (tokens, ms).

## The Pi Agent layer: who really decides

KOVARA is not an agent: it is the layer below the agent. Decisions are made by **Pi Agent**, running on a 1.9 GiB laptop and talking through six tools. The model reasoning right now is not a cloud service: it is `qwen3.8-flash-next-iq3_xxs`, served by **Strata** on the 64 GB GMKtec EVO-X2 Pro on the same LAN. The experts stay subordinate tools: text in, text (or PNG) out, never a shell, never files.

### The agent: 6 tools, no magic

`kovara-extension` exposes `kovara_health_check`, `kovara_model_status`, `kovara_select_expert`, `kovara_run_task`, `kovara_memory_search`, `kovara_memory_store`. Transport is HTTPS with the LAN certificate as CA and a session key file with 0600 permissions: with 0644 the extension refuses it.

### The agent's brain is local

Provider `strata`, endpoint `http://192.168.1.22:8080/v1`, model `qwen3.8-flash-next-iq3_xxs`: 204,800 token context, image input active, declared cost zero because there is no provider to pay. `/health` answers `{"loaded": true}` on the LAN.

### Tool calls: proposed by the model, executed by the agent

The Core forwards the tools to the expert model and returns structured calls (`finish_reason: tool_calls`), with the XML parser as fallback for models that emit XML in the text. **No call is executed by the Core**: applying it stays the coordinator's decision.

| tool | what it does |
|---|---|
| kovara_health_check | Core status and node resources |
| kovara_model_status | service reachable, model loaded, match |
| kovara_select_expert | which expert the Router would pick, and why |
| kovara_run_task | queue, experts and (for image) PNG on the Core disk |
| kovara_memory_search | hybrid FTS5 + vector search, mode declared |
| kovara_memory_store | indexes a document as a new version |

## The experts

Six roles on two ports. The tok/s columns come from the 2026-11-24 benchmark ([docs/BENCHMARK.md](docs/BENCHMARK.md)) and are reproducible with `scripts/benchmark_experts.py`.

### General / Coder · MiniCPM5-2B

coder-minicpm5-2b · Q4_K_M · ctx 8192 · preload

Native tool calling verified 5 out of 5 with tools actually executed; full `content`. It is also the General expert (an operator decision, justified by the numbers).

### Vision · MiniCPM-V-4.7-1B

vision-minicpm-v47 · Q4_K_M + mmproj f16 · --image-max-tokens 1024

Real test on a test image: 4 expected findings out of 4 (without `--image-max-tokens`: 2 out of 4, measured under-sampling).

### OCR · MiniCPM-OCR-1.0

ocr-minicpm10 · Q4_K_M + mmproj f16 · 529 MB + 901 MB

Documents and tables read on the Jetson, without going through external services.

### Memory · Nomic embed v1.5

:8081 · 768 dim · resident, guarded service

Hybrid memory: adaptive chunking, FTS5 (BM25) and Nomic vectors fused with Reciprocal Rank Fusion on `1/(60+rank)`. Each indexing creates a version; old ones stay searchable and conflicts are declared, not silently resolved.

### Image · FLUX.2 [klein] 4B

:8084 shim one-shot (sd-cli) · FLUX.2 klein 4B Q4_0 · CUDA su Orin · :8083 SD1.5 fallback

No textual fallback: `kind=image` lands here or the task fails with a declared reason. The shim launches `sd-cli` as a new process per task, because a resident sd-server with FLUX kept 4.1-5.3 GB and failed on the third consecutive generation. PNGs land in `data/generated/`; Pi receives path, bytes and sha256, never base64.

### Model Manager and swapping

llama-swap v275 · 8 profiles · ttl 600 s

Declared but not downloaded models come out as `installed: false`: the Core refuses the task instead of pretending. LFM2.5-8B (3.7 GB) and another generative model cannot coexist: 1.73 GB free versus 4.48 GB with MiniCPM5-2B.

## With KOVARA, without KOVARA

Same laptop, same Pi Agent, same prompt, same GGUF file. Every line below was run on this node on 2026-11-27. The question was not "is KOVARA better?" but "what can I do that I cannot do without it, and what does it cost": the answer is about **capability**, not intelligence.

### Cannot run here; runs there

This laptop: 1 CPU, 1934 MB total RAM, 641 MB available, no usable GPU. Neither stable-diffusion nor FLUX.2 start here (2.46 GB of weights plus a 1.67 GB Qwen3-4B text encoder plus a 168 MB VAE). With KOVARA the same session produced **42 images and 10 GIFs** on a 10-12 W Jetson, with seed, steps, CFG, timings and sha256 of every file.

### Specialists on call, not one model only

Pi alone talks to one model (`qwen3.8-flash-next-iq3_xxs`, 204,800 token context). KOVARA exposes **8 profiles** on llama-swap and loads them one at a time. Measured on the same screenshot: OCR MiniCPM-OCR-1.0 in **24.6 s**, the same content to the vision expert in **67.2 s**. The Router states the choice with reasons: `kind=web -> webreader`, `general` excluded because it does not accept images.

### Memory that carries across sessions

Pi sessions do not share a semantic memory of their own. `kovara_memory_store` indexes a document as a **new version** (measured: 4 chunks, 768-dimension vectors) and `kovara_memory_search` retrieves it with exact FTS5 + vectors, declaring the `mode` actually used and marking the previous version as superseded instead of overwriting it.

| same request, two paths | measured time | what comes back |
|---|---|---|
| `curl` diretto a llama-swap (:8080, MiniCPM5-2B) | 16.1 s and 16.3 s with the model warm; 20.5 s on the first call (swap) | 300 output tokens, all in `reasoning_content`, `content` empty: no usable answer |
| `kovara_run_task``kind=code` (stesso GGUF, `max_tokens 300`) | 11.6 s as reported by the Core | 217 tokens, full `content` and syntactically valid code |

What I did not measure, and it must be said: the full round trip (extension -> HTTPS -> Core queue -> Router -> inference -> back) is longer than the 11.6 s the Core reports, because the Core counts its own inference. I never timed the end-to-end tool call.

Actual marginal cost of the image work: 529.0 s of inference for 16 keyframes at a measured 12.0 W draw = **1.76 Wh**. At 0.25 €/kWh that is €0.0004 for those 16 files; 1000 images would cost 0.11 kWh and €0.03. API keys: 0. Cloud calls: 0.

### What KOVARA does not add

- It does not make Pi smarter: the coordinator model has 204,800 token context and reads images better than the vision experts. In this session layout and contrast reading stayed with Pi (CSS measurements 7.6-16.2:1), because the web expert claimed problems that measurements then refuted.
- The output must be executed and verified elsewhere. Measured today: the returned code passed `ast.parse` but running it gave `mediana([3,1,2]) = None` (missing import hidden by an `except Exception`).
- Small experts have 8192 token context. With long prompts MiniCPM5-2B burns the budget in `reasoning_content`: it happened twice in this session, and the raw call returned empty `content`.
- On dark images the web expert answered "too dark" on 10 of 10 frames and "yes" to every control question. It became useful only after numeric luminance correction (copies in `build/qc/`).
- No parallelism: one worker per host and one generative model at a time. Two heavy tasks add up in time, they do not split.
- It is not a public API: `POST /tasks` from the laptop without a key answers 401 (and 429 after a few attempts). The normal path stays the extension tools.

### Worth it? job by job

| job | worth it | why, measured |
|---|---|---|
| generate images | YES | 62 `image` tasks across the 6 sessions of this work. On the laptop you could have done 0: 1 CPU, 641 MB free, no GPU |
| read screenshots and documents | YES | 23 `web` tasks + 1 `ocr`: 24.6 s against 67.2 s on the same file. Only on brightened images: on dark frames the expert said "too dark" 10 times out of 10 |
| memory across sessions | YES | Exact FTS5 + 768-dimension vectors, versions never overwritten. Pi alone has no memory of its own: here there are 1212 chunks over 45 documents |
| code and reasoning | NO | use Pi: the coordinator model has 204,800 token context, the small experts 8192. Across the 6 sessions there were 17 `code` + 3 `coder` tasks, and the output still needed verification |
| speed | PARITY | 16.1-16.3 s the direct path (with empty `content`) against the 11.6 s the Core reports: the same model does not get faster. The full round trip is longer and I did not measure it |
| parallelism and throughput | NO | one worker per host, one generative model at a time: two heavy tasks add up in time, they do not split |

The structural reason: Pi's brain runs on the 64 GB GMKtec. The Jetson is the only board with a GPU in this house and, without KOVARA, the agent could not use it: there is no way to tell it "load MiniCPM-V for this image, then stable-diffusion for this scene, then unload it". KOVARA is that way, with the check on which model was actually served.

In one line: yes, because it is the only way the laptop uses the Jetson (8 GGUF profiles with swap, stable-diffusion, Nomic and OCR, at 1.76 Wh for 16 images and zero API keys). No, if you were after smarter answers: those come from the coordinator model.

Where the "why, measured" column comes from: `python3 build/conta_uso_sessioni.py --cartella .../--home-marco-test--` counts records in the session files. Over the 6 sessions of this work: **254 `kovara_run_task` calls**, of which (where the record carries a readable `kind`) 62 `image`, 23 `web`, 18 `general`, 17 `code`, 3 `vision`, 3 `coder`, 1 `ocr`, plus 138 control calls (36 `model_status`, 26 `select_expert`, 26 `memory_search`, 26 `memory_store`, 24 `health_check`).

To repeat the measurements of this section: `python3 build/confronto_percorsi.py` (fixed prompt, real wall time of the direct path measured with `time.perf_counter`, static analysis of the returned code without executing it), `curl -s http://192.168.1.24:8080/v1/models` for the profiles (8 ids) and, in the Core repository, `scripts/benchmark_experts.py` for tok/s, swap, RSS and power draw.

## Measured numbers

Snapshot 2026-11-26 · every line has a verification command in `docs/MEASURED.md`

## Declared limits

None of these lines is hidden in a changelog. They are what makes the project useful to anyone copying it.

- One process, one worker per host: horizontal scaling is not planned.
- One generative model at a time on the Jetson: the host lock blocks two generative experts in parallel.
- The first task toward a model that is not loaded pays the swap: 7.5-11.7 s (up to 36.4 s with a cold file).
- Tool calling on LFM2.5-8B-A1B: 1 out of 5, the model burns the budget in `reasoning_content`. That is why General is MiniCPM5-2B.
- TTFT is not measured in live tasks (no streaming): it exists only in the benchmarks.
- Self-signed TLS certificate and in-memory JWT revocations: a restart loses them, a token stays valid for 900 s.
- The memory does not learn by itself: only what the operator sends gets indexed.
- Experts have no shell and no file access: they return structured text only (or PNG).
- ResourceMonitor measures the Core host; on the Jetson measurements are taken by hand over SSH, with no continuous monitoring.

## How to reproduce it

### 1 · Core node (Raspberry Pi)

```
cd KOVARA
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
python scripts/make_tls_cert.py            # LAN EC P-256 certificate
.venv/bin/python scripts/core_launcher.py  # uvicorn + TLS :8082
.venv/bin/python -m pytest -q              # 146 passed
```

### 2 · Expert node (Jetson Orin Nano)

```
scripts/jetson_prepare_expert.sh       # llama.cpp + GGUF models
scripts/jetson_migrate_to_llama_swap.sh  # llama-swap v275, swap.yaml
scripts/jetson_build_sd_cuda.sh          # stable-diffusion.cpp without CUTLASS
scripts/jetson_install_sd_server.sh   # :8083 + systemd jetson-sd-server.service (SD1.5)
scripts/jetson_install_flux2_klein.sh # FLUX.2 klein 4B weights + text encoder + VAE
scripts/jetson_flux_shim.py           # :8084, one-shot shim of sd-cli (kovara-flux-shim.service)
```

### 3 · An image task (the one that makes the clips)

```
POST /tasks {
  "kind": "image",
  "prompt": "photoreal ... dev board ... six glowing bulbs on a wooden desk ...",
  "negative_prompt": "text, letters, watermark, logo, cartoon",
  "width": 512, "height": 512, "steps": 4, "cfg_scale": 1.0,
  "seed": 4603, "count": 1
}
# -> data/generated/<task>-0.png  (path, bytes, sha256 in the result)
# FLUX.2: 4 steps / cfg 1.0 = 71-75 s measured; 20 steps / cfg 6.0 (Core default) = 180 s
```

Then, on the coordinator node:

```
python3 build/optimize_frames.py        # measures keyframes, fixes luminance, compresses
python3 build/make_clips.py             # builds every clip
python3 build/make_clips.py --only board --lato 260 --fps 7 --colori 128 --suffix=-web
```
## What the image expert actually produces

Both GIFs are keyframes of `kind=image` tasks run on the Jetson (FLUX.2 [klein] 4B,
4 steps, cfg 1.0) and assembled by the `build/` pipeline of the site: the same
commands in the section above.

![Six experts wired to one core](assets/clips/clip-sei-fili-web.gif)
![Work board, frame by frame: the image expert at 4 sampling steps](assets/clips/clip-board-lavoro-web.gif)

## What is in this branch

| Path | What it holds |
|---|---|
| `core/` | FastAPI Core: Router SMART, SmartQueue, ModelManager, EventBus, memory, dashboard |
| `extension/kovara-extension/` | the Pi extension that exposes the 6 `kovara_*` tools |
| `config/experts.json` | experts as they are configured on the Core node (aligned to `marco-raspPy`) |
| `config/jetson/swap.yaml` | llama-swap profiles as loaded on the Jetson (`preload: []`, `ttl: 300`) |
| `scripts/` | node installers, `deploy_core.sh`, `publish_github.sh`, `make_readme_from_site.py` |
| `systemd/` | unit files exported from the nodes, with the node mapping in `systemd/README.md` |
| `docs/ARCHITECTURE.md` | nodes, ports, task flow |
| `docs/BENCHMARK.md` | tok/s and latency benchmarks |
| `docs/MEASURED.md` | every number on the site, with the command that verifies it |
| `docs/TESTS.md` | test suites and what each one covers |
| `docs/OPERATIONS.md` | day-to-day operations, health checks, rollback |
| `docs/STATUS.md` | the former README: status, versions, closing checks |
| `gh-pages` branch | the published site: `index.html`, `assets/`, `build/` |

The README is regenerated from the site, not edited by hand:

```
python3 scripts/make_readme_from_site.py --out README.md --pytest-count 146
```

## License

MIT, see [LICENSE](LICENSE). The same text is published with the site on the
`gh-pages` branch.

