# KOVARA — ROLLBACK

Principio (master plan §19): diagnosticare → verificare i rischi → creare backup
→ applicare una modifica reversibile → testare → confermare oppure rollback.
Massimo cinque tentativi per problema, poi rapporto.

## Backup disponibili

```bash
scripts/backup.sh              # snapshot codice+config+docs+database coerente
scripts/restore.sh <archivio>            # estrazione di verifica
scripts/restore.sh <archivio> --force    # ripristino effettivo
```
Destinazione attuale: `~/KOVARA-backups` (permessi 0600).
La destinazione centrale prevista dal piano (GMKtec) **non è ancora collegata**:
nessun trasferimento verso un altro host è stato configurato.

## Rollback del Core

| Situazione | Azione | Rollback |
|---|---|---|
| Core con comportamento errato | `kill $(pgrep -f "[u]vicorn core.api")` | nessun effetto permanente: coda e stato restano in SQLite |
| Modifica a `config/experts.json` | ripristino dal backup oppure `git checkout config/experts.json` | immediata |
| Database corrotto o prova da rifare | `scripts/restore.sh <archivio> --force` | ripristino della copia `.db` coerente |
| Estensione Pi problematica | `scripts/uninstall_extension.sh` | rimuove solo `~/.pi/agent/extensions/kovara-extension` |
| venv KOVARA | cancellazione della sola directory `.venv` **solo con autorizzazione** e ricreazione da `requirements.txt` | `requirements.txt` è versionato |

## Rollback dei task

- Task falliti restano in SQLite con `error` e numero di tentativi: nessuna
  riscrittura automatica.
- `POST /tasks/<id>/cancel` ferma un task in coda; un task in esecuzione non è
  interrompibile in questa fase (nessun meccanismo di cancellazione HTTP verso
  l'esperto implementato).
- Un task marcatosi `interrupted` dopo un arresto viene riaccodato solo se ha
  tentativi residui, altrimenti `needs_review`.

## Rollback dei modelli (llama-swap sulla Jetson)

Nel caso il gestore modelli sulla Jetson dovesse essere rimosso, lo stato precedente
era: `lfm25.service` attivo su 8080 (unit file **mai modificato né rimosso**) e
`llama-embed.service` su 8081.

```bash
# dalla Jetson (serve sudo)
bash /home/jetson/ai/jetson_rollback_llama_swap.sh
```

Il script: ferma `llama-swap.service`, lo disabilita, rimuove
`/etc/systemd/system/llama-swap.service` (l'originale resta versionato in
`systemd/jetson-llama-swap.service`), riattiva `lfm25.service` e verifica che 8080 e
8081 tornino come prima. `llama-embed.service` non viene mai toccato.

Verifica dopo il rollback:

```bash
ssh jetson@192.168.1.24 'systemctl is-active lfm25.service llama-embed.service'
curl -s http://192.168.1.24:8080/v1/models | python3 -m json.tool   # un solo modello
```

Rollback del modello Coder (se non lo si vuole più sulla Jetson):

```bash
ssh jetson@192.168.1.24 'rm -f /home/jetson/ai/models/minicpm5-2b/MiniCPM5-2B-Q4_K_M.gguf && rmdir /home/jetson/ai/models/minicpm5-2b'
```

Da fare **solo** dopo aver tolto la voce `coder-minicpm5-2b` da
`config/jetson/swap.yaml` e aver ricaricato llama-swap: cancellare il file prima
lascia un modello dichiarato ma inesistente.

Nessun modello è stato scaricato o sostituito. Quando sarà implementato:
- mai sovrascrivere `LFM2.5-8B-A1B-UD-Q3_K_M.gguf`;
- mantenere versione attiva + precedente;
- nessuna cancellazione automatica;
- `installed: false` in `config/experts.json` è l'interruttore rapido: il Core
  rifiuta l'esperto senza toccare i servizi.

## Cosa NON è testato

Rollback di servizi systemd (non installati), rollback di backup su host remoto
(non configurato), rollback di un modello GGUF (nessun modello installato).
