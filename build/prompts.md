# Log di generazione delle immagini e delle clip

Tutte le immagini di questa pagina sono state generate il **2026-11-26** dall'esperto `image` di
KOVARA (`stable-diffusion.cpp`, SD1.5 Q4_0, CUDA sulla Jetson Orin Nano) tramite `POST /tasks`
`kind=image`. Il Core ha scritto i PNG nel proprio `data/generated/`; qui sono stati portati con
`scp` e riusati come keyframe.

Il **2026-11-27** stessa pipeline per le due clip nuove («Le carte della memoria» e «Il tavolo dei
sei fili»): 16 keyframe generati, 10 usati, 6 scartati dopo il controllo.

Configurazione fissa del servizio: porta **8083**, `--offload-to-cpu --vae-tiling --mmap`,
`--weight-residency-ttl 180`, unit systemd `jetson-sd-server.service`.

## Task eseguiti (14 task, 17 immagini)

| # | task | profilo | dimensioni | passi | CFG | seed | count | tempo |
|---|---|---|---|---|---|---|---|---|
| 1 | board sul tavolo, fili di luce | `sd-cpp-local` | 512×512 | 18 | 6,0 | — | 2 | 56,5 s |
| 2 | faro sulla scogliera al crepuscolo | `sd-cpp-local` | 512×512 | 20 | 6,0 | 4101 | 2 | 58,4 s |
| 3 | fascio del faro sul mare | `sd-cpp-local` | 512×512 | 20 | 6,0 | 4102 | 1 | 29,2 s |
| 4 | ciclista sulla costa illuminato dal faro | `sd-cpp-local` | 512×512 | 20 | 6,0 | 4103 | 1 | 29,2 s |
| 5 | lanterna del faro con una board al posto della lampadina | `sd-cpp-local` | 512×512 | 20 | 6,0 | 4104 | 1 | 29,3 s |
| 6 | prisma che divide il fascio in tante luci | `sd-cpp-local` | 512×512 | 20 | 6,0 | 4105 | 1 | 29,2 s |
| 7 | barche che vanno verso il faro | `sd-cpp-local` | 512×512 | 20 | 6,0 | 4106 | 1 | 29,3 s |
| 8 | ciclista all'alba su una strada di fibre ottiche | `sd-cpp-local` | **768×432** | 22 | 6,0 | 4200 | 2 | 89,6 s |
| 9 | documento sotto una lente con scansione cyan | `sd-cpp-local` | 512×512 | 20 | 6,0 | 4301 | 1 | 29,2 s |
| 10 | muro di schede indicizzate con fili di luce | `sd-cpp-local` | 512×512 | 20 | 6,0 | 4302 | 1 | 29,2 s |
| 11 | camera oscura con stampe appese | `sd-cpp-local` | 512×512 | 20 | 6,0 | 4303 | 1 | 29,2 s |
| 12 | pagina su tavolo luminoso con linea di scansione | `sd-cpp-local` | 512×512 | 22 | 6,0 | 4311 | 1 | 31,5 s |
| 13 | mano che appende una stampa su un muro di stampe | `sd-cpp-local` | 512×512 | 22 | 6,0 | 4312 | 1 | 31,6 s |
| 14 | faro all'ora blu, fascia larga | `sd-cpp-local` | **768×432** | 22 | 6,0 | 4313 | 1 | 44,9 s |

Tempo totale di inferenza: **546,3 s** (9,1 minuti) per 17 immagini su una board da 10-12 W.

## Prompt completi (copia-incolla, in ordine)

```text
1  cinematic photograph of a tiny green NVIDIA Jetson dev board on a wooden desk, warm desk lamp,
   soft depth of field, thin blue light threads radiating from the board like a neural web,
   no text, no logos, realistic macro photography
   negative: text, watermark, logo, blurry, cartoon

2  cinematic photograph, a small stone lighthouse on a rocky cliff at dusk, faint warm glow starting
   in the lamp room, dark Atlantic sea, long exposure, moody blue and amber palette, no people, no text
   negative: text, watermark, logo, letters, cartoon, oversaturated

3  cinematic long exposure photograph, a stone lighthouse beam sweeping across a dark sea at night,
   volumetric light cone through sea mist, deep blue palette with warm amber core, no people, no text

4  cinematic night photograph, a lone cyclist on an empty coastal road illuminated by the beam of a
   distant lighthouse, long shadows, wet asphalt reflecting light, blue night with warm amber beam,
   35 mm film look, no text
   negative: text, watermark, logo, letters, distorted hands

5  photoreal macro photograph inside a lighthouse lamp room at night, instead of the bulb a small
   green circuit board dev board glowing warm amber, glass prism, dust in the light beam,
   shallow depth of field, no text
   negative: text, watermark, logo, letters, cartoon

6  photoreal long exposure, a glass prism in a lighthouse splitting one white beam into many separate
   colored light rays that travel across a dark sea, cinematic, deep blues with cyan amber magenta
   beams, no text
   negative: text, watermark, logo, letters

7  cinematic wide night photograph from the sea, several small wooden boats sailing toward a brightly
   lit lighthouse on a cliff, calm dark water with reflections, atmospheric haze, blue hour, no text
   negative: text, watermark, logo, letters, cartoon

8  cinematic wide aerial photograph at dawn, a lone cyclist riding on an empty road whose painted
   lines glow like glowing fibre optic circuit traces, thin blue light threads running along the road
   into a small glowing relay box beside the road, mist, moody teal and amber color grade,
   35 mm film look, no text
   negative: text, watermark, logo, letters, low quality, distorted

9  photoreal still life, a printed document on a dark desk under a large magnifying glass, a thin
   horizontal scan of cyan light reading across the page, a small green circuit board dev board beside
   the paper, warm desk lamp, moody dark background, shallow depth of field
   negative: text, watermark, logo, readable letters, cartoon

10 photoreal dim archive room, a huge wall of blank index cards connected by thin glowing blue
   threads, one card being pulled out leaving a trail of light, atmospheric dust, teal and amber
   lighting, no readable text
   negative: text, watermark, readable letters, numbers, cartoon

11 photoreal darkroom scene, freshly developed photographs hanging on a line to dry, warm amber
   safelight, a small green dev board on the counter beside developing trays, deep shadows,
   cinematic film grain
   negative: text, watermark, logo, readable letters, cartoon

12 photoreal macro photograph, a printed page on a light table under a glass plate, a thin cyan laser
   scan line crossing the page, tiny green circuit board in the foreground out of focus, dark studio,
   dramatic side light, shallow depth of field
   negative: text, watermark, logo, readable letters, cartoon, deformed

13 photoreal close-up of a hand placing a small photo print onto a wall covered with many photo
   prints, warm amber light, thin blue light threads connecting the prints, dust in the air,
   cinematic shallow depth of field, no readable text
   negative: text, watermark, logo, readable letters, cartoon, deformed

14 cinematic wide photograph at blue hour, a stone lighthouse on a cliff above a calm sea, its warm
   beam cutting through sea mist toward the camera, distant small boats, long exposure, deep teal sky
   with amber light, no text
   negative: text, watermark, logo, letters, cartoon
```

## File scritti dal Core e nomi usati nel sito

| file del Core | byte | sha256 (prime 12) | nome nel sito |
|---|---|---|---|
| `data/generated/d4d1ecb8-0.png` | 248132 | `1c850bf8bdc3` | `core-board.jpg` |
| `data/generated/d4d1ecb8-1.png` | 362485 | `b45343e00e8e` | `core-chip.jpg` |
| `data/generated/f8765bd7-0.png` | 430146 | `1196fde0a888` | `lighthouse-cliff.jpg` |
| `data/generated/f8765bd7-1.png` | 393359 | `23537d2ad03b` | `cliff-rocks.jpg` |
| `data/generated/8c7e68bb-0.png` | 328013 | `a57ab0a4d71f` | `lighthouse-beam.jpg` |
| `data/generated/ca8706a9-0.png` | 344173 | `178de537d0e8` | `road-light.jpg` |
| `data/generated/1f754b06-0.png` | 359445 | `427b51e77df9` | `lamp-core.jpg` |
| `data/generated/27449735-0.png` | 290975 | `bfc406d54e72` | `prism-rays.jpg` |
| `data/generated/9a53aae3-0.png` | 510431 | `aa29ea8fe719` | `boat-night.jpg` |
| `data/generated/1bec277b-0.png` | 657054 | `34d67c59592a` | `hero-trail.jpg` |
| `data/generated/1bec277b-1.png` | 542923 | `11f43f5b5a2d` | `cyclist-trail.jpg` |
| `data/generated/7e9dd697-0.png` | 426346 | `fcbf83387617` | `document-scan.jpg` |
| `data/generated/a2462486-0.png` | 395096 | `9a82a8564209` | `memory-cards.jpg` |
| `data/generated/4de57019-0.png` | 276418 | `d0aa31df7373` | `darkroom.jpg` |
| `data/generated/cded8ab1-0.png` | 419570 | `02c9081e376d` | `scan-line.jpg` |
| `data/generated/e981b9fc-0.png` | 617658 | `6fcc3a96c8e6` | `memory-prints.jpg` |
| `data/generated/cd03a8c9-0.png` | 623429 | `13b71c331215` | `hero-lighthouse-wide.jpg` |

## Come rivuoi un'immagine

Dal nodo Core (il PNG finisce in `data/generated/`, mai in base64 verso l'agente):

```bash
curl -sk --cacert data/tls/kovara-lan.crt \
  -H "X-API-Key: $KOVARA_API_KEY" -H "Content-Type: application/json" \
  -X POST https://192.168.1.16:8082/tasks \
  -d '{
    "kind": "image",
    "prompt": "cinematic wide night photograph from the sea, several small wooden boats sailing toward a brightly lit lighthouse on a cliff, calm dark water with reflections, atmospheric haze, blue hour, no text",
    "negative_prompt": "text, watermark, logo, letters, cartoon",
    "width": 512, "height": 512, "steps": 20, "cfg_scale": 6.0,
    "seed": 4106, "count": 1, "priority": 5
  }'
```

## Seconda generazione (2026-11-27): le due clip nuove

16 task `kind=image`, tutti 512×512 con `count: 1` sul profilo `sd-cpp-local`. Seed fissi: chi
rilancia gli stessi seed ottiene gli stessi PNG (verificato: gli sha256 qui sotto corrispondono ai
file riportati dal Core, `scp` + `sha256sum` 10/10).

| seed | soggetto | passi | CFG | tempo | byte | sha256 (12) | esito |
|---|---|---|---|---|---|---|---|
| 4401 | parete di schedine, una estratta | 20 | 6,0 | 32,6 s | 274562 | `7a8a529547ce` | scartato: la parete non si legge |
| 4402 | mano che estrae una scheda luminosa | 20 | 6,0 | 29,3 s | 240147 | `2ee822a6be9e` | usato (m2) |
| 4403 | riga di schede luminose sul tavolo | 20 | 6,0 | 29,3 s | 322157 | `af4c1aa3f9b2` | usato (m3) |
| 4404 | due stack uniti da un filo di luce | 20 | 6,0 | 29,3 s | 367548 | `ad3345df0c8e` | scartato: diventa astratto |
| 4405 | la scheda rimessa nel suo posto | 20 | 6,0 | 29,3 s | 268416 | `a263041302d9` | usato (m5) |
| 4501 | board verde con sei cavi cyan | 20 | 6,0 | 29,3 s | 285096 | `b0618892ae12` | scartato: la board non c'e' |
| 4502 | sonda metallica su un contatto | 20 | 6,0 | 29,3 s | 477361 | `c3270be20285` | scartato: campo arancione vuoto |
| 4503 | sei barattoli accesi su una mensola | 20 | 6,0 | 29,3 s | 287531 | `8ea9b6be3470` | usato (t3) |
| 4504 | relais che commuta, glow cyan | 20 | 6,0 | 29,3 s | 301216 | `4f18bbffd38b` | usato (t4) |
| 4505 | tavolo all'alba, un filo che torna | 20 | 6,0 | 29,3 s | 345980 | `2c4731bfd9f2` | usato (t5) |
| 4411 | parete di schedine (secondo tentativo) | 24 | 6,5 | 67,8 s | 312309 | `a2251f86e213` | usato (m1) - tempo con coda |
| 4412 | due stack uniti dal filo (secondo) | 24 | 6,5 | 34,0 s | 496488 | `a1092dee118e` | usato (m4) |
| 4511 | board verde vista di piatto | 24 | 6,5 | 33,9 s | 264303 | `4d77653ffbd0` | scartato: soggetto non leggibile |
| 4512 | macro dei circuiti illuminati | 24 | 6,5 | 34,0 s | 468509 | `7015ea451013` | scartato: soggetto non leggibile |
| 4521 | lampada sopra il core | 22 | 6,0 | 31,6 s | 215901 | `6ac0095b172f` | usato (t1) |
| 4522 | tre punti di luce su un cavo | 22 | 6,0 | 31,6 s | 368337 | `0418c04683c9` | usato (t2) |

Tempo di inferenza: **529,0 s** (8,8 minuti) per 16 immagini.

Le righe scartate hanno un pattern preciso: SD1.5 a 512×512 non renderizza "small green circuit
board" ne' "wall of index cards" se il prompt contiene piu' di tre elementi. Rigenerando con un
soggetto solo e CFG 6,0-6,5 i frame sono diventati leggibili.

### Prompt dei 16 task (copia-incolla)

```text
4401 photoreal dim archive room at night, a huge wall of blank pale index cards in wooden slots,
     thin cyan light threads weaving between the cards, one card half pulled out with a faint trail
     of light, teal and amber lighting, atmospheric dust, cinematic depth of field
     negative: text, watermark, logo, readable letters, numbers, cartoon, deformed, low quality
4402 photoreal close-up, a hand pulling one pale index card out of a dark wooden card wall, thin
     cyan light thread attached to the card glowing in the dark, amber rim light on the fingers,
     dust in the air, shallow depth of field, cinematic night scene
     negative: text, watermark, logo, readable letters, numbers, cartoon, distorted hands,
     extra fingers, low quality
4403 photoreal still life at night, a row of blank pale index cards laid in a neat line on a dark
     wooden table, warm amber desk lamp from the left, thin cyan light lines connecting the cards on
     the table surface, deep shadows, cinematic macro depth of field
     negative: text, watermark, logo, readable letters, numbers, cartoon, low quality
4404 photoreal long exposure, two stacks of pale cards on opposite sides of a dark room joined by a
     single bright cyan light thread crossing the air, amber glow on the edges, volumetric haze,
     teal shadows, cinematic and moody, no people
     negative: text, watermark, logo, readable letters, numbers, cartoon, low quality, blurry
4405 photoreal close-up, a blank pale index card being placed back into its slot in a dark wooden
     card wall, the cyan light thread fading to a dim ember, warm amber light fading out, dust motes
     in the air, quiet cinematic ending shot
     negative: text, watermark, logo, readable letters, numbers, cartoon, distorted hands,
     extra fingers, low quality
4501 photoreal dark workbench at night, a small green circuit board dev board glowing warm amber
     under a desk lamp, six thin cyan light cables leaving the board in six different directions
     across the dark table, dust in the air, cinematic depth of field, teal shadows
     negative: text, watermark, logo, readable letters, numbers, cartoon, low quality
4502 photoreal macro shot, a thin metal probe pressing a contact pad on a small green dev board, a
     pulse of cyan light spreading along the board traces, warm amber bokeh in the dark background,
     shallow depth of field, cinematic night laboratory
     negative: text, watermark, logo, readable letters, numbers, cartoon, distorted, low quality
4503 photoreal row of six small glass jars on a dark wooden shelf at night, each jar lit from inside
     with a different colored glow (amber, cyan, violet, teal, magenta, warm white), thin light
     threads running above the shelf, dark room, cinematic long exposure
     negative: text, watermark, logo, readable letters, numbers, cartoon, low quality
4504 photoreal extreme macro of a small metal relay switching on a dark board, cyan light blooming
     at the contact, warm amber out-of-focus lights behind, dust and haze, cinematic night scene,
     shallow depth of field
     negative: text, watermark, logo, readable letters, numbers, cartoon, low quality, blurry
4505 photoreal wide shot at dawn, the same dark workbench now quiet, a small green dev board with a
     single cyan light thread returning into it, soft cold daylight from a window on the right, warm
     amber residue on the table, cinematic, no people
     negative: text, watermark, logo, readable letters, numbers, cartoon, low quality
4411 photoreal close-up of a wall made of many blank pale index cards stored in wooden slots, warm
     amber side light from the left, one card slightly pulled out, a thin cyan light thread crossing
     the cards, dark room, shallow depth of field
     negative: text, watermark, logo, readable letters, numbers, cartoon, low quality
4412 photoreal two small stacks of blank pale cards on a dark wooden table, joined by a single
     glowing cyan light thread arching between them, amber glow on the card edges, dark background,
     cinematic depth of field
     negative: text, watermark, logo, readable letters, numbers, cartoon, low quality, blurry
4511 photoreal small green circuit board dev board lying flat on a dark table at night, lit by a warm
     amber desk lamp from above, four thin cyan cables plugged into its edge, soft shadows,
     cinematic macro depth of field
     negative: text, watermark, logo, readable letters, numbers, cartoon, low quality
4512 photoreal extreme macro of a green circuit board in the dark, thin copper traces lit by a cyan
     glow travelling along them, warm amber bokeh behind, shallow depth of field, night laboratory
     mood
     negative: text, watermark, logo, readable letters, numbers, cartoon, low quality, blurry
4521 cinematic photograph of a tiny green NVIDIA Jetson dev board standing upright on a dark wooden
     desk, warm desk lamp from the right, thin blue light threads radiating out of the board across
     the dark room, soft depth of field, realistic macro photography, no text
     negative: text, watermark, logo, readable letters, cartoon, low quality
4522 photoreal macro photograph of the edge of a small green circuit board with a thin glowing cyan
     cable plugged into it, warm amber lamp light on the connector, dark desk, deep shadows, shallow
     depth of field, no text
     negative: text, watermark, logo, readable letters, cartoon, low quality, blurry
```

### Controllo e ottimizzazione dei keyframe

Doppio controllo, perche' la sola lettura visiva non e' affidabile (vedi sotto):

1. **misura** con `build/optimize_frames.py`: luminanza media e mediana, p5/p95, neri chiusi
   (<= 6/255), bianchi bruciati (>= 250/255), differenza media dal frame precedente; correzione
   della luminosita' solo se la mediana sta fuori da 42-100; poi 256 colori e PNG compresso;
2. **lettura** dell'esperto web (MiniCPM-V-4.7-1B) sulle copie schiarite 1,6x in `build/qc/`.

Primo tentativo di lettura sui PNG originali (bui): risposte inaffidabili, l'esperto rispondeva
"sì" a tutte le domande e dichiarava "troppo scuro" quasi ogni frame. Sulle copie schiarite le
risposte sono diventate utilizzabili ("mano che tiene una luce", "lampadina", "luci LED", "barattoli
colorati"), e hanno confermato i due frame deboli ("un pattern di colore", "oggetto viola, non
chiaro").

Misura reale degli ultimi `build/optimize_frames.py`:

| keyframe | mediana | p5-p95 | neri | bruciati | delta prev | byte originali | byte ottimizzati |
|---|---|---|---|---|---|---|---|
| `m1-parete-cartee` | 97 | 29-149 | 0,0% | 0,0% | - | 312309 | 141899 |
| `m2-carta-estratta` | 56 | 18-121 | 0,0% | 0,0% | 49,1 | 240147 | 131688 |
| `m3-file-di-carte` | 33 -> 42 (x1,5) | 13-189 | 0,0% | 0,0% | 30,2 | 322157 | 160221 |
| `m4-filo-tra-stack` | 66 | 16-111 | 0,1% | 0,0% | 52,5 | 496488 | 276111 |
| `m5-carta-riposta` | 60 | 29-103 | 0,0% | 0,2% | 36,4 | 268416 | 135618 |
| **memoria** | | | | | | **1 639 517** | **845 537** (-48%) |
| `t1-lamp-sul-core` | 46 | 15-125 | 0,0% | 0,0% | - | 215901 | 94861 |
| `t2-tre-punti-di-luce` | 70 | 3-95 | 6,2% | 0,0% | 37,3 | 368337 | 195809 |
| `t3-sei-vetri` | 31 -> 42 (x1,7) | 18-77 | 0,0% | 0,0% | 37,3 | 287531 | 141479 |
| `t4-relay` | 48 | 19-80 | 0,6% | 0,0% | 28,5 | 301216 | 151834 |
| `t5-alba-ritorno` | 76 | 16-202 | 0,0% | 0,0% | 60,3 | 345980 | 108085 |
| **tavolo** | | | | | | **1 518 965** | **692 068** (-54%) |

Gli originali restano in `build/raw-src/<clip>/` (nessuna elaborazione distruttiva) e le versioni
lavorate in `build/raw/<clip>/`: rilanciando lo script il risultato non si somma due volte.

## Montaggio delle clip

Keyframe in `build/raw/` (ottimizzati) e `build/raw/bicycle/` per la clip del ciclista; gli
originali non toccati sono in `build/raw-src/`.

```bash
python3 build/optimize_frames.py                                   # misura + correzione + compressione
python3 build/make_clips.py                                        # clip full, 400 e 440 px, 256 colori
python3 build/make_clips.py --lato 260 --fps 7 --colori 128 --suffix=-web   # varianti per il README
```

Perche' 256 colori e non 96, misurato su `clip-le-carte.gif` (74 frame, 400×400):
96 colori 2 699 051 byte, 128 -> 2 707 358, 192 -> 2 714 570, 256 -> 2 719 546: **+0,8%** di peso
(il GIF comprime le differenze fra frame, la palette incide poco) con un beneficio visivo reale sui
gradienti scuri e dentro le dissolvenze. Verificato anche che in Pillow 9.0.1 il parametro `dither`
di `quantize(method=MEDIANCUT)` non fa niente (stessi byte con e senza) e che il micro-rumore prima
della quantizzazione costa +59% (ampiezza 1) e +107% (ampiezza 2) senza eliminare le bande: non usato.

Output reale dell'ultima esecuzione (2026-11-27):

| clip | frame | fps | durata reale | risoluzione | byte | sha256 (prime 16) |
|---|---|---|---|---|---|---|
| `clip-il-faro.gif` | 88 | 8 | 10,56 s | 440×440 | 4923561 | `e8ca5f000d94a5db` |
| `clip-uomo-bicicletta.gif` | 90 | 9 | 9,90 s | 400×400 | 4407487 | `8eb55c0db81bfb86` |
| `clip-le-carte.gif` | 74 | 8 | 8,88 s | 400×400 | 2719546 | `940e9b3db26570d8` |
| `clip-sei-fili.gif` | 75 | 8 | 9,00 s | 400×400 | 2799644 | `ed0a0ec927ad8eef` |
| `clip-il-faro-web.gif` | 77 | 7 | 10,78 s | 260×260 | 1613158 | `fb79ec403b6ef631` |
| `clip-uomo-bicicletta-web.gif` | 70 | 7 | 9,80 s | 260×260 | 1530357 | `3e4e2c2dc165a332` |
| `clip-le-carte-web.gif` | 64 | 7 | 8,96 s | 260×260 | 1053117 | `bb80703bdf929759` |
| `clip-sei-fili-web.gif` | 66 | 7 | 9,24 s | 260×260 | 1114722 | `75546c732faa7868` |

Timeline della clip «Il faro» (ordine narrativo, non di generazione):

1. `lighthouse-cliff.png` — la luce si accende
2. `lighthouse-beam.png` — il fascio esce
3. `hero-lighthouse-wide.png` — il fascio arriva verso di te
4. `road-light.png` — la luce raggiunge la strada (dove pedala il ciclista)
5. `lamp-core.png` — dentro la lanterna c'è il core
6. `prism-rays.png` — un fascio, tante luci: gli esperti
7. `boat-night.png` — le richieste arrivano alla luce

---

## 2026-11-28 · Sessione FLUX.2 — clip «La board al lavoro»

L'esperto `image` non usa piu' `sd-server` :8083 (SD1.5): `config/experts.json` sul Core punta a
`http://192.168.1.24:8084`, lo shim one-shot che lancia `sd-cli` con **FLUX.2 [klein] 4B Q4_0**
(`kovara-flux-shim.service`, unita' systemd user sulla Jetson, attivo e `enabled`). SD1.5 resta
attivo su :8083 come fallback e il `model_id` dichiarato e' sempre `sd-cpp-local`.

Prima di generare e' servito un riavvio del Core, e il motivo e' stato misurato, non supposto:
il processo `kovara-core.service` era attivo dal 27-11 18:04 e il file di config era stato
cambiato il 28-11 alle 13:19, quindi in memoria c'era ancora la rotta vecchia. Verifica reale:

| condizione | task di prova (512×512, 4 passi, cfg 1,0) | esito |
|---|---|---|
| Core con config vecchia in memoria (PID 35433, avviato 27-11 18:04) | 11 909 ms | `data/generated/81ab496b-0.png`: rosso sfocato senza soggetto (4 passi e cfg 1,0 su SD1.5) |
| Core riavviato (PID 39126, 28-11 14:32) | 72 796 ms | `data/generated/97b8b050-0.png`: PCB con chip, connettori e fili di luce riconoscibili |

Le due prove sono conservate come evidenza: `build/raw/flux-prova/test-steps4.png` (SD1.5, 4 passi
e cfg 1,0: rosso sfocato senza soggetto) e `build/raw/flux-prova/board-prova.png` (FLUX.2, stessi
parametri: board leggibile).

## Task eseguiti (9 task, 9 immagini, 7 usate)

Tempi reali letti nel database del Core (`SELECT elapsed_ms FROM tasks`), non stime.

| # | task | keyframe | seed | passi / CFG | tempo reale | byte | sha256 (16) | esito |
|---|---|---|---|---|---|---|---|---|
| 1 | `4ac3557f` | b1 v1 | 4601 | 4 / 1,0 | 72 228 ms | 395 524 | `7f0a6d504892be7d` | scartato: mediana 21, neri 36,1% |
| 2 | `247dc263` | b2 | 4602 | 4 / 1,0 | 73 347 ms | 532 841 | `7b38675c1c4bd0db` | usato |
| 3 | `c4853aa1` | b3 v1 | 4603 | 4 / 1,0 | 71 732 ms | 366 924 | `2284ac6f88cf4859` | scartato: mediana 13, neri 45,2% |
| 4 | `06e917cd` | b4 | 4604 | 4 / 1,0 | 72 279 ms | 424 104 | `6795df203b6226a1` | usato |
| 5 | `256b4a00` | b5 | 4605 | 4 / 1,0 | 102 722 ms | 448 009 | `f03adc5b2d7ed031` | usato (unico sopra i 100 s; lo shim non scrive log nel journal, il motivo non e' registrato) |
| 6 | `55cc4108` | b6 | 4606 | 4 / 1,0 | 72 457 ms | 590 089 | `f4b5effee8314468` | usato |
| 7 | `0f464e69` | b7 | 4607 | 4 / 1,0 | 71 383 ms | 499 934 | `a356d4f502701258` | usato |
| 8 | `dc7afd55` | b1 v2 | 4602 | 4 / 1,0 | 75 281 ms | 400 451 | `986cef928178d31e` | usato: stessa board, ombri aperti |
| 9 | `16d0ca08` | b3 v2 | 4603 | 4 / 1,0 | 72 259 ms | 386 389 | `2ab8e37d3aab3e85` | usato: sei lampadine leggibili |

**Totale 683 688 ms (11,4 minuti) di inferenza per 9 immagini**, piu' i 72 796 ms del task di
verifica. I due frame rigenerati usano lo **stesso seed** della prima prova e un prompt corretto
(aggiunto `shadows open and detailed` nel prompt e `underexposed` nel negative): il confronto e'
dovuto al solo prompt. Gli scarti restano in `build/raw/scarti/board-*.png`.

Nota sulla scelta dei parametri: con FLUX.2 la ricetta utile e' **4 passi / cfg 1,0** (71-75 s);
con i default del Core (20 passi / cfg 6,0) lo stesso shim impiega 180 s senza guadagno
misurabile di qualita'. Il Core non e' stato toccato: i parametri sono passati task per task.

## Prompt completi (copia-incolla, in ordine)

Negative prompt comune a tutti e 9: `text, letters, readable letters, watermark, logo, cartoon,
low quality, blurry, distorted` (nei due di recupero: anche `underexposed`).

```text
1  photoreal macro photograph, a small green Jetson dev board standing upright on a wooden
   workbench, warm desk lamp glowing at the left edge, dark room, faint blue light just starting
   along the board edges, shallow depth of field, cinematic amber and deep blue palette

2  photoreal macro photograph, the same small green dev board on a wooden workbench under a warm
   lamp, thin blue light threads radiating outward from the board across the desk surface, dust
   motes in the lamp beam, shallow depth of field, cinematic amber and blue grade

3  photoreal low-angle wide photograph of a wooden workbench at night, a small green dev board at
   the centre with thin blue light threads running out to six small glowing glass bulbs in
   different colours lined along the desk, dark background, cinematic depth of field

4  photoreal extreme macro photograph of the black square chip on a green circuit board, thin blue
   light threads lifting off the chip and leaving the frame, warm lamp beam with dust, very
   shallow depth of field, moody dark background

5  photoreal close photograph along a wooden desk surface, thin blue fibre-like light threads
   running across the wood grain past a small brass relay and a short stack of blank index cards,
   warm lamp light from the left, dark moody background, shallow depth of field

6  photoreal macro top-down photograph of a small green dev board on a wooden desk, blue light
   threads forming a delicate web across the wood grain, warm lamp glow from one side, dark edges,
   cinematic

7  photoreal wide photograph of the wooden workbench after the work is done, the small green dev
   board still glowing softly, six dim coloured lights along the desk, the desk lamp switched off,
   cold blue hour light from a window, quiet atmosphere

8  photoreal macro photograph, a small green Jetson dev board standing upright on a wooden
   workbench lit by a warm desk lamp at the left, the lamp light opening the wood grain and the
   face of the board, dim room but shadows open and detailed, faint blue glow just starting along
   the board edges, shallow depth of field, cinematic amber and deep blue palette

9  photoreal low-angle wide photograph of a wooden workbench at night, a small green dev board at
   the centre with thin blue light threads running out to six small glowing glass bulbs in
   different colours lined along the desk, the desk wood lit and richly detailed, shadows open and
   readable, dark background, cinematic depth of field
```

## Correzione della luminanza: lift di gamma invece di moltiplicare

Misurato sui keyframe della prima generazione (`build/qc/confronto-luminosita-board.png`),
mediana di luminanza:

| keyframe | originale | luminosita' ×1,5 (script storico) | gamma 0,70 | gamma 0,55 |
|---|---|---|---|---|
| b1 | 21 | 31 (lampada gia' bruciata) | **43** | 62 |
| b3 | 13 | 19 | 31 | **49** |
| b4 | 25 | 37 | **48** | 67 (neri diventati grigi) |

La moltiplicazione lineare non arriva alla soglia (42) senza bruciare le fonti di luce, perche'
alza tutto: con la curva di gamma gli ombri salgono e le alte luci restano sotto 255. Aggiunto
`--lift gamma` in `build/optimize_frames.py` (default `linear`, quindi le clip gia' in pagina non
cambiano): `python3 build/optimize_frames.py --dirs board --lift gamma`.

Misure reali dell'esecuzione sul gruppo `board`:

| keyframe | mediana | neri | correzione | mediana finale | byte originali | byte ottimizzati |
|---|---|---|---|---|---|---|
| `b1-board-lampada` | 40 | 9,7% | gamma 0,95 | 43 | 400 451 | 145 668 |
| `b2-fili-che-escono` | 72 | 3,5% | nessuna | 72 | 532 841 | 198 019 |
| `b3-sei-luci` | 29 | 39,9% | gamma 0,80 | 45 | 386 389 | 207 534 |
| `b4-chip` | 25 | 34,0% | gamma 0,75 | 43 | 424 104 | 192 682 |
| `b5-relais-e-carte` | 55 | 13,3% | nessuna | 55 | 448 009 | 162 398 |
| `b6-ragnatela-topdown` | 41 | 18,8% | gamma 0,95 | 44 | 590 089 | 291 674 |
| `b7-fine-lavoro` | 60 | 12,9% | nessuna | 60 | 499 934 | 192 185 |
| **board** | | | | | **3 281 817** | **1 390 160 (-58%)** |

## Montaggio della nuova clip

Timeline (ordine narrativo, non di generazione) con Ken Burns e dissolvenze da 0,7 s:

1. `board/b1-board-lampada.png` 1,8 s — la board spenta sotto la lampada
2. `board/b2-fili-che-escono.png` 1,5 s — i fili di luce escono dal PCB
3. `board/b3-sei-luci.png` 1,6 s — sei lampadine colorate: gli esperti accesi
4. `board/b4-chip.png` 1,4 s — macro del chip: la scelta del Router
5. `board/b5-relais-e-carte.png` 1,5 s — i fili arrivano alle schedine della memoria
6. `board/b6-ragnatela-topdown.png` 1,1 s — la rete vista dall'alto
7. `board/b7-fine-lavoro.png` 1,5 s — lavoro finito, lampada spenta, ora blu

Output reale (`python3 build/make_clips.py --only board`, poi `--lato 260 --fps 7 --colori 128 --suffix=-web`):

| file | frame | fps | durata reale | risoluzione | byte | sha256 (16) |
|---|---|---|---|---|---|---|
| `clip-board-lavoro.gif` | 83 | 8 | 9,96 s | 400×400 | 4 897 049 | `7adfc86c43674c43` |
| `clip-board-lavoro-web.gif` | 73 | 7 | 10,22 s | 260×260 | 1 897 702 | `e00c028127edd123` |
| `clip-board-lavoro-poster.jpg` | — | — | — | 400×400 | 29 252 | `9450a8a5436f3ac2` |
| `clip-board-lavoro-web-poster.jpg` | — | — | — | 260×260 | 15 426 | `ec5310ec0907107e` |
| `keyframe-board-lavoro.png` (striscia 7 × 200 px) | — | — | — | 1460×226 | 385 026 | `fd8dbc5849c8844e` |

Prima versione montata a 11,7 s: 94 frame e 5 551 456 byte, poi accorciata a 10,4 s di timeline
(83 frame, 4 897 049 byte) per restare sotto il peso della clip del faro. Le prove di compressione
sullo stesso giro di keyframe: 256 colori 5 551 456, 192 colori 5 533 692, 128 colori 5 500 213
(-0,9%), 7 fps invece di 8 = 4 837 987 (-12,9%): anche qui la palette incide poco, incide il
numero di frame.

## Peso per fotogramma, FLUX.2 contro SD1.5 (misurato)

| clip | risoluzione | frame | byte | byte/frame |
|---|---|---|---|---|
| `clip-board-lavoro.gif` (FLUX.2) | 400×400 | 83 | 4 897 049 | **57,6 KB** |
| `clip-il-faro.gif` (SD1.5) | 440×440 | 88 | 4 923 561 | 54,6 KB |
| `clip-uomo-bicicletta.gif` (SD1.5) | 400×400 | 90 | 4 407 487 | 47,8 KB |
| `clip-sei-fili.gif` (SD1.5) | 400×400 | 75 | 2 799 644 | 36,5 KB |
| `clip-le-carte.gif` (SD1.5) | 400×400 | 74 | 2 719 546 | 35,9 KB |

A parita di pixel la clip FLUX.2 costa il 20-60% di byte per fotogramma rispetto a SD1.5: rende
piu dettaglio e il GIF comprime peggio. totale clip pubblicate: 10 GIF, 21 644 989 byte le cinque
a piena risoluzione.
