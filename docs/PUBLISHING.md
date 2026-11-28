# Pubblicare questa pagina su GitHub Pages

1. Crea il repository (nome consigliato: `kovara`).
2. `git init && git add -A && git commit -m "landing page KOVARA bilingual"` (gia' fatto in questa cartella).
3. `git remote add origin git@github.com:<tuo-utente>/kovara.git && git push -u origin main`
4. GitHub → Settings → Pages → **Source: main branch, / (root)**.
5. La pagina sara' `https://<tuo-utente>.github.io/kovara/`.

Note:
- `.nojekyll` e' presente: Pages serve i file cosi' come sono, senza build Jekyll.
- Il README usa le varianti `*-web.gif` (260 px, ~1,5 MB) per non appesantire la home di GitHub;
  la pagina usa le clip piu' grandi (400 e 440 px).
- Lingua: la pagina parte in italiano; `?lang=en` la apre in inglese e la scelta viene ricordata.
- Nessun asset remoto: font di sistema, nessuna libreria, nessuna chiamata di rete.

## Versione locale (anteprima, prima di pubblicare)

```bash
python3 -m http.server 8100 --bind 127.0.0.1
# http://127.0.0.1:8100/            -> italiano
# http://127.0.0.1:8100/?lang=en    -> inglese
# http://127.0.0.1:8100/?static=1   -> senza animazioni (comodo per stampe e screenshot)
```

La cartella puo' anche essere copiata tale e quale come `site/` dentro il repository KOVARA:
`index.html`, `assets/`, `build/` e `docs/` sono autonomi e non richiamano nulla dall'esterno.

## Copiare la pagina sulla Jetson (192.168.1.24), se vuoi che sia li' il repository

```bash
rsync -aiR --exclude '.git' /home/marco/KOVARA-site/ jetson@192.168.1.24:/home/jetson/kovara-site/
ssh jetson@192.168.1.24 'cd /home/jetson/kovara-site && git init -b main && git add -A && git commit -m "landing page KOVARA"'
```

Non e' stato fatto da qui: la Jetson e' stata letta in sola lettura (servizi, versioni, modelli,
misure) e nessun file e' stato scritto su di essa.
