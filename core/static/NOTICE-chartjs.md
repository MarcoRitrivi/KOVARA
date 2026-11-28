# Chart.js venduto localmente

- File: `core/static/chart.umd.min.js`
- Versione: **Chart.js 4.4.1** (UMD minificato)
- Licenza: **MIT** (Chart.js © Turo, et al. — https://github.com/chartjs/Chart.js/blob/master/LICENSE.md)
- Origine: `https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js`
- SHA-256: `d2af8974e95271638772e9e9524db5b9a6f58d6ec2d5d781400447b4a31c681e`
- Dimensione: 205.399 byte

Perché copiato nel repo e non caricato da CDN: il Core serve la dashboard in LAN e
deve funzionare anche senza accesso a Internet. La pagina non contiene alcun
riferimento a CDN (verificato da `scripts/verify_dashboard.py`).

Verifica reale eseguita il 2026-11-25:

```
[PASS] Chart.js servito localmente (nessuna CDN): 205399 byte da /static/
```

e caricabilità del file (node, senza DOM):

```
Chart.js venduto: typeof window.Chart = function | versione = 4.4.1
```

Aggiornamento della libreria: scaricare la nuova versione, sostituire il file,
aggiornare qui SHA-256 e versione, poi rieseguire `scripts/verify_dashboard.py`.
