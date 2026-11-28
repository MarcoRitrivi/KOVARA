# Nodo Pi remoto (agente Pi fuori dal Raspberry)

Decisione operatore **2026-11-25**: il **Core resta sul Raspberry** (`marco-raspPy`, 949 MB),
l'**agente Pi gira su un PC desktop in LAN**. Nessuna migrazione di database, chiavi o certificato.

## Perche' cosi'

| Misura | Valore |
|---|---|
| RAM nodo Core | 949 MB totali, **285-301 MB disponibili a riposo** |
| RAM di un processo `pi` | **~210 MB RSS** (misurato: `ps -o rss=` → 215388 KB) |
| RAM del Core (uvicorn, 2 worker) | ~153 MB |
| Soglia guard | `min_free_ram_mb = 220` (`core/config.py`) |

Con un secondo `pi` sullo stesso nodo la RAM disponibile scende sotto soglia e il router
respinge i task (`RAM disponibile X MB < soglia 220 MB` in `core/resources.py` →
`ModelUnavailable: risorse insufficienti` in `core/model_manager.py`). Misurato due volte:
188 MB e 169 MB disponibili, task respinto. Spostando solo l'agente, il nodo Core torna
sopra soglia e i task vengono ammessi.

**Non cambia nulla nella resa degli esperti**: general 55 token in 3042 ms, coder 216 token in
14004 ms, OCR 8 token in 7118 ms sono decisi dalla Jetson (`192.168.1.24:8080` llama-swap,
`:8081` embeddings Nomic), non dal Raspberry.

## Cosa rimane sul Raspberry

`core.api` (systemd `kovara-core.service`), `data/kovara.db`, `data/api_keys.json`,
`data/kovara-session.key`, `data/jwt.secret`, `data/tls/`. **Nessun file viene spostato.**
Ascolto reale: `0.0.0.0:8082` con TLS (`https`/`wss`).

## 1. Sul desktop: installare Pi e l'estensione

Versione usata sul nodo: **Pi Agent 1.5.2**. Servono tre cose nella home del desktop:

```text
~/.pi/agent/extensions/kovara-extension/index.ts     # estensione (scoperta automatica)
~/kovara-client/data/tls/kovara-lan.crt              # certificato del Core, usato come CA
~/kovara-client/data/kovara-session.key              # chiave di sessione, permessi 0600
```

L'estensione si copia dal repository (`scripts/install_extension.sh` copia **solo** `index.ts`,
non anche `package.json`, per evitare un doppio caricamento):

```bash
git clone <repository KOVARA> ~/kovara-client
cd ~/kovara-client && scripts/install_extension.sh
```

In alternativa, senza clone: copiare `extension/kovara-extension/index.ts` in
`~/.pi/agent/extensions/kovara-extension/index.ts`.

## 2. Portare CA e chiave di sessione dal nodo (SFTP, senza stampare segreti)

`sshd` e' attivo su `0.0.0.0:22`. **Dai terminale del desktop** (il valore della chiave non
passa mai dal chat e non viene stampato):

```bash
mkdir -p ~/kovara-client/data/tls
sftp marco@192.168.1.16 \
  :/home/marco/KOVARA/data/tls/kovara-lan.crt  ~/kovara-client/data/tls/kovara-lan.crt \
  :/home/marco/KOVARA/data/kovara-session.key  ~/kovara-client/data/kovara-session.key
chmod 600 ~/kovara-client/data/kovara-session.key
```

Regole che il client applica davvero: la chiave da file viene usata **solo con permessi 0600**
(con 0644 l'estensione la rifiuta e le chiamate restano 401). L'alternativa e' esportare
`KOVARA_API_KEY`, preferibile **no**: un segreto in uno shell profile e' piu' esposto di un file 0600.

Se la chiave di sessione e' scaduta, va **rigenerata sul nodo** (non si puo' creare dal desktop:
`scripts/pi_session_key.py` scrive nel `keys_path` del Core, che sta sul Raspberry):

```bash
cd /home/marco/KOVARA
.venv/bin/python scripts/pi_session_key.py create --hours 72
.venv/bin/python scripts/pi_session_key.py status    # stato + corrispondenza nel Core
```

Nota: `pi_session_key.py create` revoca le `pi-session` precedenti. Se il Raspberry resta un
nodo Pi, anche la sessione locale perde la vecchia chiave (nessun errore: prende il nuovo file).

## 3. Variabili d'ambiente sul desktop

| Variabile | Valore | Note |
|---|---|---|
| `KOVARA_CORE_URL` | `https://192.168.1.16:8082` | **URL consigliato**: l'IP e' nel SAN del certificato |
| `KOVARA_TLS_CA_FILE` | `~/kovara-client/data/tls/kovara-lan.crt` | default `<cwd>/data/tls/kovara-lan.crt` |
| `KOVARA_SESSION_KEY_FILE` | `~/kovara-client/data/kovara-session.key` | default `<cwd>/data/kovara-session.key`, richiede 0600 |

`KOVARA_HOST`/`KOVARA_PORT` si usano **solo** se `KOVARA_CORE_URL` non e' impostata; con sole
quelle due, senza CA nel `<cwd>`, il client riprova anche `http://` (trasporto in chiaro).
`marco-rasppy`/`marco-raspPy` funzionano se il desktop risolve il nome: la scelta sicura e' l'IP.

Prova reale eseguita **sul nodo**, da una cartella esterna al progetto (`/tmp`), che dimostra
che le tre variabili bastano a un client remoto:

```text
core: ok v0.1.0 (uptime 5018.5s)
trasporto: https://192.168.1.16:8082 (KOVARA_CORE_URL)
ram disponibili 181 MB / 949 MB, cpu 28.8%, disco libero 8657 MB, temp 41.9 C
```

Sanita' del trasporto, verificata dal nodo verso i nomi dichiarati nel certificato:

```text
curl --cacert data/tls/kovara-lan.crt https://192.168.1.16:8082/health  -> HTTP 200
curl --cacert data/tls/kovara-lan.crt https://marco-rasppy:8082/health  -> HTTP 200
SAN certificato: localhost, marco-raspPy, 192.168.1.16, 127.0.0.1 (CN marco-raspPy, valido fino al 2029-02-27)
```

## 4. Verifica sul desktop (dopo il setup)

```bash
cd ~/kovara-client
pi --no-session --no-builtin-tools --tools 'kovara_*' \
  -p 'Usa kovara_health_check e poi kovara_run_task (kind=general, max_tokens 250, "restituisci esattamente una parola: rosso"). Riporta gli output grezzi.'
```

Esito atteso:

```text
core: ok v0.1.0 · trasporto: https://192.168.1.16:8082 (KOVARA_CORE_URL)
esperto: general · modello servito: .../MiniCPM5-2B-Q4_K_M.gguf · contenuto: rosso
```

Errori possibili e motivo reale:

| Errore | Causa | Azione |
|---|---|---|
| `certificato KOVARA non verificato: mettere il CA in KOVARA_TLS_CA_FILE` | CA assente o URL diverso dal SAN | impostare `KOVARA_TLS_CA_FILE` e usare `https://192.168.1.16:8082` |
| `401` su `kovara_model_status` / `kovara_run_task` | chiave mancante, file con permessi > 0600, o chiave scaduta | `chmod 600`, oppure `pi_session_key.py create` sul nodo e nuovo SFTP |
| `429` | tentativi falliti esauriti (`login_max_failed_attempts=5`, blocco `login_lockout_seconds=600`) | attendere la fine del blocco; non riprovare a raffica con la chiave sbagliata |
| `risorse insufficienti` | il **nodo Core** ha meno di 220 MB liberi | non e' colpa del desktop: liberare RAM sul Raspberry o rivedere la soglia |
| `content_vuoto_budget_esaurito` | `max_tokens` troppo basso (ragionamento esaurisce il budget) | usare `max_tokens >= 200` |

## 5. Dashboard

Nessuna differenza: dal browser del desktop `https://192.168.1.16:8082/` → pulsante **Accedi**
(API key → sessione JWT, ttl 900 s). Il certificato e' autoprodotto: l'avviso del browser va
accettato, oppure `data/tls/kovara-lan.crt` importato come autorita' di certificazione.

## 6. Limiti dichiarati (non risolti da questa scelta)

- Trasporto cifrato ma **self-signed**: la fiducia va stabilita a mano su ogni macchina.
- La soglia `min_free_ram_mb=220` **non e' modificabile a caldo**: esiste solo `GET /settings`,
  non `PATCH /settings`. Cambiarla significa `Environment=KOVARA_MIN_FREE_RAM_MB=...`
  nell'unit systemd (o `config/.env.local`) e riavvio del servizio.
- Se si spostasse anche il Core, vanno spostati a mano perche' **non sono nei backup**
  (`scripts/restore.sh`): `data/api_keys.json`, `data/kovara-session.key`, `data/jwt.secret`,
  `data/tls/`, piu' `data/kovara.db*` e il certificato rigenerato con il nuovo IP nel SAN.
- Il Raspberry resta il collo di bottiglia di **RAM/orchestrazione** (285-301 MB liberi),
  non di inferenza.
