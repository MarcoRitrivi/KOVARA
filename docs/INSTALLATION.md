# KOVARA — INSTALLAZIONE

## prerequisite verificati su questo host

- Debian 13 (trixie), Python 3.11.9, Node v24.21.0, git 2.47.3.
- PyPI raggiungibile (HTTP 200).
- RAM 905 MiB, ~400-440 MiB liberi; disco 8.2 GB liberi.
- `sudo` richiede password: le unità systemd non sono installabili senza intervento umano.

## 1. Ambiente (gia eseguito)

```bash
cd /home/marco/KOVARA
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Versioni realmente installate: vedi `docs/INSTALLATION_PLAN.md` §3.
Il venv è dedicato: **non** riusare `~/myvenv3119` (alimenta il servizio RAG attivo).

## 2. Database e API key

```bash
.venv/bin/python scripts/bootstrap.py
```
Crea `data/kovara.db` (WAL) e `data/api_keys.json` (permessi 0600, solo digesto
SHA-256). Il valore in chiaro è mostrato una sola volta.

Per renderlo disponibile a Pi Agent:

```bash
.venv/bin/python scripts/bootstrap.py --print-env   # stampa la riga export
```
Aggiungere la riga `export KOVARA_API_KEY=...` al proprio profilo shell.
**Non** scrivere la chiave in file del progetto, nei log o nella documentazione.

Rotazione (revoca la precedente):

```bash
.venv/bin/python scripts/bootstrap.py --name kovara-local --rotate
```

## 3. Avvio del Core

Manuale (usato adesso):

```bash
scripts/run_core.sh          # 127.0.0.1:8082
```

Verifica:

```bash
.venv/bin/python scripts/smoke_test.py
.venv/bin/python -m pytest
```

systemd (modello pronto, **non ancora installato** perche' `sudo` richiede password
su questo host):

```bash
sudo bash scripts/install_systemd.sh      # copia, daemon-reload, enable --now
sudo bash scripts/uninstall_systemd.sh    # rollback completo
```

Bind corrente: **0.0.0.0:8082** (decisione operatore 2026-11-24) sia nello script di
avvio manuale sia nell'unità systemd: accesso dalla LAN privata protetto da API key, HTTP in
chiaro. Per tornare al solo localhost: `KOVARA_HOST=127.0.0.1 scripts/run_core.sh`.
Il modello non crea dipendenze che possano ritardare Nomic.

## 4. Estensione Pi Agent

```bash
scripts/install_extension.sh      # copia in ~/.pi/agent/extensions/kovara-extension
scripts/uninstall_extension.sh    # rimozione
```

Prova senza installazione:

```bash
pi -e ./extension/kovara-extension/index.ts --print "usa kovara_health_check"
```

Strumenti registrati: `kovara_health_check`, `kovara_model_status`,
`kovara_select_expert`, `kovara_run_task`, `kovara_memory_search`
(quest'ultimo risponde onestamente che la Fase 4 non è implementata).

Configurazione dell'estensione solo via variabili d'ambiente:
`KOVARA_CORE_URL` (default `http://127.0.0.1:8082`), `KOVARA_API_KEY`.

## 5. Cosa NON è installato

- nessun modello GGUF scaricato;
- unita systemd KOVARA **non installata** (script pronti: `install_systemd.sh` /
  `uninstall_systemd.sh`, serve sudo);
- nessuna Dashboard Django;
- nessun certificato HTTPS/WSS;
- nessuna modifica a `models.json`, `settings.json`, Strata, Nomic, llama-server, myllmwiki-rag.
