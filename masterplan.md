# KOVARA MASTER PLAN
## KOVARA Intelligence Engine
### One Core. Many Minds.

**Versione:** 1.0  
**Stato:** Piano di implementazione  
**Lingua operativa:** Italiano  
**Coordinatore:** Qwen Flash Next tramite Pi Agent  
**Architettura:** Local-first, modulare, autonoma e adattiva

---

# 1. MISSIONE

Realizzare KOVARA, un sistema di orchestrazione multi-modello locale che utilizza due macchine:

- GMKtec EVO-X2 Pro: coordinatore centrale, KOVARA Core e Pi Agent.
- NVIDIA Jetson Orin Nano Super 8GB: esecuzione degli esperti AI e servizio Nomic.

KOVARA deve poter scegliere autonomamente il modello più adatto a ogni attività, organizzare lavori multipli, gestire la memoria, controllare le risorse hardware, recuperare dagli errori e fornire un'interfaccia centralizzata.

Il principio fondamentale è:

**One Core. Many Minds.**

Qwen Flash Next rimane il coordinatore principale. Gli esperti sono strumenti specializzati subordinati al Core, non orchestratori indipendenti.

# 2. REGOLE FONDAMENTALI DI ESECUZIONE

Agisci autonomamente, ma con prudenza tecnica.

Puoi eseguire senza chiedere conferma per ogni singolo passaggio:
- Analisi e audit.
- Installazione di dipendenze non distruttive.
- Creazione di directory e file nuovi.
- Sviluppo del codice.
- Creazione di servizi systemd nuovi.
- Download autorizzati di modelli.
- Test, benchmark e verifiche.
- Configurazioni nuove e reversibili.
- Backup e documentazione.

Devi invece fermarti e chiedere autorizzazione esplicita prima di:
- Cancellare modelli, dati, configurazioni o backup.
- Sovrascrivere configurazioni esistenti protette.
- Modificare firewall, regole di rete o sicurezza generale.
- Esporre servizi su Internet.
- Inviare dati privati a servizi cloud.
- Sostenere costi o utilizzare API a pagamento.
- Modificare Strata, configurazioni principali di Pi Agent o Nomic senza necessità dimostrata.
- Eseguire operazioni irreversibili o con rischio significativo di perdita di dati.
- Interrompere servizi esistenti senza una migrazione verificata e autorizzata.

Non fingere mai di aver installato, testato, verificato o configurato qualcosa.

Se una funzionalità non è stata provata, dichiarala non verificata.

Non creare cicli di tentativi infiniti. Massimo cinque tentativi di autocorrezione per ogni problema, poi diagnostica e rapporto.

Non invocare subagenti automaticamente. Il plugin pi-subagents eventualmente presente non deve essere utilizzato senza autorizzazione esplicita.

Non concedere ai modelli esperti accesso arbitrario alla shell.

# 3. HARDWARE E CONFIGURAZIONE ESISTENTE

## 3.1 GMKtec EVO-X2 Pro

Hardware:
- RAM: 68 GB.
- Ruolo: coordinatore principale.
- Pi Agent: versione storicamente installata 1.5.2.
- Modello principale: Qwen Flash Next.
- Servizio Strata.

Configurazione storica conosciuta:
- Provider Pi: `strata`
- Endpoint: `http://192.168.1.22:8080/v1`
- API: `openai-completions`
- Modello: `qwen3.8-flash-next-iq3_xxs`

Questi valori sono informazioni storiche da verificare.

**PROTEZIONE OBBLIGATORIA:**
Non modificare provider Strata, endpoint, modello principale, `models.json` o configurazione Pi Agent senza una necessità verificata e autorizzazione esplicita.

GMKtec deve rimanere il coordinatore centrale.

## 3.2 NVIDIA Jetson Orin Nano Super

Hardware:
- RAM: 8 GB.
- IP storico: `192.168.1.24`.
- Ruolo: esecuzione degli esperti locali.

Installazione storica:
- llama.cpp: `/home/jetson/ai/llama.cpp`
- Eseguibile: `/home/jetson/ai/llama.cpp/build/bin/llama-server`
- Modelli: `/home/jetson/ai/models/`

Modello General storico:
`/home/jetson/ai/models/lfm2.5-8b-a1b/LFM2.5-8B-A1B-UD-Q3_K_M.gguf`

Servizi storici:
- Porta 8080: server LFM2.5.
- Porta 8081: Nomic embeddings.

**NOMIC SULLA PORTA 8081 DEVE RIMANERE ATTIVO E PROTETTO.**

LFM2.5-8B-A1B è il modello General di riferimento e deve essere preservato.

Non presumere che i servizi siano attualmente attivi, che le porte siano libere o che i percorsi siano invariati.

La Jetson ha risorse limitate. In passato l'utilizzo simultaneo dei servizi ha lasciato meno di 1 GB di RAM disponibile.

La priorità è stabilità, poi qualità, poi velocità.

# 4. FASE ZERO — AUDIT OBBLIGATORIO

Questa è la prima attività da eseguire.

**Non installare ancora KOVARA e non modificare configurazioni.**

Devi raccogliere informazioni reali su entrambe le macchine.

## 4.1 Audit GMKtec

Verifica:
- Sistema operativo e versione.
- CPU, RAM e dischi.
- GPU e acceleratori disponibili.
- Python e versioni.
- Pi Agent e versione effettiva.
- Provider Strata.
- Servizi in esecuzione.
- Porte aperte.
- Configurazioni esistenti.
- Directory disponibili.
- Spazio disco.
- Strumenti di sviluppo.
- Possibilità effettive di comunicazione con Jetson.

## 4.2 Audit Jetson

Verifica:
- Sistema operativo e kernel.
- Architettura hardware.
- RAM, swap e memoria disponibile.
- CPU, GPU e temperature.
- Versione CUDA, se disponibile.
- llama.cpp e relative capacità.
- Modelli GGUF installati.
- Servizi systemd.
- Porte TCP in ascolto.
- Stato reale di LFM2.5 e Nomic.
- Spazio disco.
- Librerie e dipendenze disponibili.

Comandi iniziali indicativi, da adattare all'ambiente reale:

```bash
systemctl list-units --type=service --state=running
systemctl list-unit-files
sudo ss -ltnp
free -h
df -h
uname -a
python3 --version
```

Sulla Jetson verifica specificamente:

```bash
sudo ss -ltnp | grep -E ':8080|:8081'
```

Individua i servizi relativi a llama.cpp e Nomic senza modificarli.

Verifica le configurazioni di avvio e i log, rispettando i permessi disponibili.

## 4.3 Rapporto dell'audit

Prima di qualsiasi modifica produci:

`AUDIT_REPORT.md`

Deve contenere:
- Stato GMKtec.
- Stato Jetson.
- Servizi e porte.
- Modelli presenti.
- Risorse disponibili.
- Dipendenze.
- Problemi individuati.
- Rischi.
- Compatibilità.
- Operazioni che richiedono autorizzazione.
- Architettura di installazione proposta.

Distingui sempre:
- Dato verificato.
- Dato storico.
- Ipotesi.
- Elemento non verificabile.

Se non hai accesso effettivo a una macchina, non simulare l'audit. Richiedi gli output necessari attraverso gli strumenti realmente disponibili.

# 5. ARCHITETTURA GENERALE

KOVARA deve essere modulare, ma non eccessivamente frammentato.

Il Core sarà sviluppato in Python.

Architettura:

- KOVARA Core
- Router intelligente
- Smart Queue
- Model Manager
- Resource Monitor
- Memory Manager
- Event Bus
- Logging e diagnostica
- API e sicurezza
- Pi Agent Extension
- Dashboard

Non creare microservizi inutili. Separare i componenti quando serve per isolamento, stabilità o gestione indipendente.

## 5.1 KOVARA Core

Responsabilità:
- Ricevere le richieste.
- Comprendere l'obiettivo.
- Selezionare gli esperti.
- Organizzare sequenze di lavoro.
- Gestire risultati e verifiche.
- Controllare errori.
- Coordinare gli strumenti Pi Agent.
- Gestire la coda.
- Consultare la memoria.
- Restituire risposte finali.

Il Core deve mantenere il controllo dell'intero flusso.

## 5.2 KOVARA Router

Strategia: SMART.

Deve:
- Scegliere automaticamente l'esperto.
- Combinare più esperti quando necessario.
- Evitare chiamate inutili.
- Considerare RAM e disponibilità.
- Valutare la complessità del compito.
- Utilizzare fallback espliciti.
- Verificare i risultati.

Non confondere la possibilità di combinare esperti con l'esecuzione simultanea dei modelli sulla Jetson.

# 6. MODELLI ED ESPERTI

Strategia di implementazione: STAGED.

Installare e validare un esperto alla volta.

## 6.1 KOVARA Coder

Modello candidato:
`MiniCPM5-2B-GGUF`

Quantizzazione iniziale candidata:
Q4_K_M.

Ruolo:
- Programmazione.
- Analisi del codice.
- Modifiche software.
- Debugging.
- Supporto a Pi Agent.

Requisito critico:

La model card descrive un formato di tool calling XML. Questo non significa che llama.cpp e Pi Agent possano eseguire automaticamente tali chiamate.

Devi verificare realmente:
1. Formato prodotto dal modello.
2. Compatibilità del server.
3. Conversione in chiamate strutturate.
4. Compatibilità con il protocollo degli strumenti Pi.
5. Esecuzione di un vero strumento.
6. Gestione degli errori.
7. Rispetto delle autorizzazioni.

Se non funziona, non dichiarare il tool calling operativo.

Puoi valutare un adapter o un backend alternativo soltanto dopo aver verificato compatibilità e consumo di risorse sulla Jetson.

Gli esperti non devono avere accesso diretto alla shell.

## 6.2 KOVARA General

Modello:
`LFM2.5-8B-A1B`

Ruolo:
- Ragionamento generale.
- Analisi.
- Sintesi.
- Fallback del sistema.

Preservare il modello già installato.

## 6.3 KOVARA Vision

Modello candidato:
`MiniCPM-V-4.7-1B-GGUF`

Ruolo:
- Comprensione immagini.
- Analisi visiva.
- Descrizione di immagini e contenuti.

Verificare anche i requisiti del componente multimodale e della relativa configurazione.

## 6.4 KOVARA OCR

Modello candidato:
`MiniCPM-OCR-1.0-GGUF`

Ruolo:
- OCR.
- Documenti.
- Tabelle.
- Formule.
- Estrazione di testo.

Caricamento su richiesta.

## 6.5 KOVARA Memory

Servizio Nomic esistente:
- Proteggere il servizio.
- Non interromperlo.
- Non cambiare la porta 8081.
- Non sostituirlo senza autorizzazione.

## 6.6 KOVARA Image

La generazione di immagini tramite provider esterni è una funzionalità futura.

Non attivare provider, account, API o servizi a pagamento.

Non inviare contenuti privati a servizi esterni.

# 7. MODEL MANAGER

KOVARA Manager gestirà i modelli sulla Jetson.

Funzioni:
- Avvio e arresto controllati.
- Caricamento su richiesta.
- Controllo della memoria.
- Gestione delle versioni.
- Health check.
- Verifica della compatibilità.
- Fallback.
- Benchmark.
- Rollback.

Regola assoluta:

**Un solo modello generativo alla volta sulla Jetson.**

Nomic deve rimanere sempre attivo.

Valuta `llama-swap` come possibile gestore dei modelli, ma non installarlo automaticamente.

Prima verifica:
- Compatibilità con la versione llama.cpp presente.
- Gestione dei modelli multimodali.
- Controllo delle porte.
- Comportamento sulla RAM disponibile.
- Integrazione con Nomic.
- Capacità di non interrompere il servizio esistente.

Non assumere che llama-swap sia la scelta corretta prima dell'audit.

## Versionamento modelli

Per ogni esperto mantenere:
- Versione attiva.
- Versione precedente funzionante.
- Configurazione.
- Benchmark.
- Data installazione.
- Licenza.
- Percorso.
- Stato di validazione.

Nessuna cancellazione automatica dei modelli.

# 8. SMART QUEUE

Implementazione: Python asyncio.

Non installare Redis come requisito.

Funzioni:
- Priorità.
- Accodamento.
- Stato attività.
- Pause.
- Ripresa.
- Annullamento controllato.
- Gestione errori.
- Recupero dopo riavvio.
- Riuso del modello caricato.
- Pianificazione delle richieste.

La coda deve essere persistente attraverso SQLite.

Quando il sistema si riavvia, deve poter distinguere:
- Attività completate.
- Attività in attesa.
- Attività interrotte.
- Attività da riprendere.
- Attività da verificare.

Evitare doppie esecuzioni accidentali.

Le attività indipendenti sul GMKtec possono procedere in parallelo quando le risorse lo consentono.

La Jetson mantiene il vincolo di un solo modello generativo attivo.

# 9. DATABASE

Database principale: SQLite.

Utilizzo:
- Configurazioni operative.
- Stato dei lavori.
- Smart Queue.
- Metadati.
- Cronologia.
- Eventi.
- Stato degli esperti.
- Dati di monitoraggio selezionati.
- Riferimenti alla memoria.

Valutare WAL e transazioni appropriate.

Progettare un singolo percorso di scrittura coordinato quando necessario, evitando conflitti tra processi.

Non utilizzare il database SQLite come archivio indiscriminato di file pesanti.

Nomic rimane separato.

# 10. API E COMUNICAZIONE

## 10.1 Framework Core

FastAPI.

Funzioni:
- API asincrone.
- Documentazione OpenAPI.
- Validazione input.
- Gestione errori.
- Health check.
- Endpoint di controllo.
- Streaming.

## 10.2 Comunicazione GMKtec-Jetson

Sistema ibrido:
- HTTP REST per richieste e comandi.
- WebSocket per streaming, eventi e aggiornamenti.

Verificare prima i protocolli realmente supportati dai server esistenti.

Non modificare endpoint storici senza una migrazione verificata.

## 10.3 Autenticazione

Sistema ibrido:
- API Key distinte per i servizi interni.
- JWT per gli utenti della dashboard.
- HTTPS/WSS per le connessioni protette.

Le chiavi devono essere:
- Generate in modo sicuro.
- Conservate fuori dal codice.
- Escluse dai log.
- Non inserite nella documentazione.
- Ruotabili.

Non considerare la LAN da sola una garanzia di sicurezza.

L'implementazione dei certificati deve essere compatibile con i dispositivi e i client reali.

Nessuna esposizione Internet.

# 11. PI AGENT EXTENSION

Creare una vera estensione locale chiamata:

`kovara-extension`

Non creare una skill separata.

Deve integrarsi con Pi Agent e utilizzare soltanto API e meccanismi effettivamente supportati dalla versione installata.

Strumenti previsti:

- `kovara_select_expert`
- `kovara_run_task`
- `kovara_model_status`
- `kovara_memory_search`
- `kovara_health_check`

I nomi sono proposte da verificare con Pi Agent 1.5.2.

Funzioni:
- Selezione esperto.
- Invio richiesta.
- Consultazione stato.
- Ricerca memoria.
- Health check.

La Extension deve delegare a KOVARA Core.

Pi Agent rimane responsabile dell'esecuzione degli strumenti disponibili.

Gli esperti restituiscono risultati strutturati. Il Core decide cosa applicare.

Non creare accessi shell arbitrari.

Le operazioni su file e terminale devono passare attraverso gli strumenti Pi Agent autorizzati.

Non modificare Strata o la configurazione principale di Pi Agent se non strettamente necessario e autorizzato.

Non invocare subagenti automaticamente.

# 12. EVENT BUS

Sistema: Python asyncio Event Bus.

Gestione degli eventi interni:
- Task created.
- Task queued.
- Task started.
- Expert loaded.
- Expert unloaded.
- Task completed.
- Task failed.
- Recovery started.
- Recovery completed.
- Rollback.
- Resource warning.
- Model health change.
- Memory update.

I moduli devono essere il più possibile indipendenti.

Non utilizzare Redis Pub/Sub.

Gli eventi destinati alla dashboard saranno distribuiti tramite WebSocket.

# 13. RESOURCE MONITOR

Libreria principale: psutil.

Monitorare:
- CPU.
- RAM.
- Swap.
- Disco.
- Rete.
- Processi.
- Utilizzo dei servizi.

Per GPU, temperature e acceleratori usare gli strumenti specifici effettivamente disponibili sui due dispositivi.

Non inventare metriche se non sono accessibili.

## Politica adattiva

Priorità:
1. Stabilità.
2. Qualità.
3. Velocità.

Il sistema deve:
- Verificare RAM disponibile prima del caricamento.
- Evitare sovraccarichi.
- Adattare il context alla memoria reale.
- Scaricare modelli non utilizzati quando sicuro.
- Proteggere Nomic.
- Evitare interferenze con i servizi esistenti.
- Attivare fallback quando necessario.

Non presumere che il contesto 32K sia attualmente configurato su LFM2.5: verificarlo.

# 14. KOVARA MEMORY

Architettura ibrida e a lungo termine.

Componenti:
- Nomic embeddings.
- SQLite FTS5.
- Markdown.
- SQLite operativo.
- Git.

## 14.1 Ricerca

Strategia:
Nomic + FTS5.

Nomic ricerca semanticamente.

FTS5 ricerca:
- Nomi.
- Codici.
- Identificativi.
- Parole esatte.
- Termini tecnici.

Combinare i risultati.

## 14.2 Chunking

Strategia adattiva.

Trattare in maniera differente:
- Markdown.
- PDF.
- Codice.
- Tabelle.
- Documentazione.
- Testi lunghi.

Conservare metadati e provenienza.

Non separare intestazioni, contenuti e tabelle in modo da perdere il loro significato.

## 14.3 Reranking

Strategia ibrida adattiva.

Combinare:
- Punteggio semantico.
- Punteggio testuale.
- Provenienza.
- Attendibilità.
- Data.
- Contesto.

Un modello reranker dedicato è opzionale e deve essere giustificato dai benchmark.

Non occupare inutilmente la RAM Jetson.

## 14.4 Versionamento

Git + SQLite.

Git:
- Documenti Markdown.
- Conoscenze.
- Procedure.
- Documentazione.
- Configurazioni versionabili.

SQLite:
- Eventi.
- Stato progetti.
- Metadati.
- Cronologia operativa.

## 14.5 Conflitti

Strategia HUMAN.

Quando vengono trovate informazioni contraddittorie:
- Non sovrascrivere automaticamente.
- Conservare le versioni.
- Mostrare fonti e date.
- Evidenziare la versione più recente.
- Attendere decisione dell'utente.

Distinguere sempre fatti verificati e ipotesi.

## 14.6 Apprendimento

Strategia SUGGEST.

Analizzare conversazioni e risultati per individuare informazioni utili.

Proporre cosa salvare.

Le conoscenze permanenti richiedono approvazione dell'utente.

La memoria operativa può registrare automaticamente lo stato tecnico delle attività.

## 14.7 Memory Explorer

Integrare nella dashboard:
- Conoscenze.
- Progetti.
- Relazioni.
- Fonti.
- Date.
- Conflitti.
- Cronologia.
- Versioni.

# 15. DASHBOARD KOVARA

Nome: KOVARA Command Center.

Stile:
- Cyber.
- Nero antracite.
- Blu elettrico.
- Dettagli viola.
- Linee luminose.
- Grafici live.
- Aspetto moderno.

Tecnologia:
- Django.
- Django Templates.
- HTML.
- CSS.
- JavaScript.
- Chart.js.

Non introdurre React o altri framework frontend obbligatori.

## 15.1 Funzioni

Dashboard responsive per PC, tablet e smartphone.

Pannelli:
- Overview.
- Hardware.
- Modelli.
- Smart Queue.
- Task.
- Memory Explorer.
- Log.
- Benchmark.
- Backup.
- Impostazioni.
- Notifiche.

Controlli:
- Avvio e arresto esperti.
- Gestione coda.
- Pausa attività.
- Consultazione rapporti.
- Monitoraggio risorse.
- Consultazione stato servizi.

Non offrire una console root o una shell arbitraria dalla dashboard.

Ogni azione deve utilizzare API autorizzate e controllate.

## 15.2 Autenticazione dashboard

Login obbligatorio.

Prevedere:
- Username e password.
- Hashing sicuro.
- JWT.
- Scadenza sessioni.
- Logout.
- Protezione CSRF dove applicabile.
- Limitazione tentativi di login.
- Nessuna password in chiaro.

Non introdurre ruoli avanzati nella prima versione.

## 15.3 Grafici

Chart.js.

Visualizzare:
- CPU.
- RAM.
- GPU.
- Temperature.
- Token al secondo.
- TTFT.
- Latenza.
- Attività.
- Code.
- Benchmark.

Aggiornamenti live tramite WebSocket.

## 15.4 Lingua

Italiano per:
- Interfaccia.
- Messaggi.
- Notifiche.
- Rapporti.
- Documentazione.

Mantenere in inglese identificativi, nomi dei modelli e termini tecnici originali.

# 16. NOTIFICHE

Sistema multi-canale predisposto.

Prima versione:
- Dashboard.
- Storico eventi.
- Informativo.
- Avviso.
- Errore.

Telegram, email e altri servizi possono essere integrati in futuro.

Non attivare account, servizi esterni o costi senza autorizzazione.

# 17. BACKUP

Destinazione centrale: GMKtec.

La Jetson deve poter inviare backup dei dati previsti al GMKtec.

Backup:
- Memoria.
- Documentazione.
- Configurazioni KOVARA.
- Database.
- Stato operativo necessario.
- Versioni e metadati.

Obbligatorio:
- Snapshot prima di ogni modifica importante.
- Verifica integrità.
- Versionamento.
- Restore assistito.
- Protezione dei dati.

Frequenza personalizzabile dalla dashboard:
- Frequenza.
- Orari.
- Retention.
- Spazio massimo.

Non inventare una retention definitiva.

Non cancellare automaticamente modelli o backup.

Proteggere segreti e credenziali.

# 18. LOGGING E OSSERVABILITÀ

Livello: FULL.

Tracciare:
- Attività.
- Esperto.
- Motivazione della scelta.
- Tempi.
- Risorse.
- Tool utilizzati.
- Operazioni.
- Errori.
- Tentativi di recupero.
- Rollback.
- Test.
- Risultati.

I log devono essere consultabili dalla dashboard.

Non registrare indiscriminatamente contenuti privati.

Redigere:
- Password.
- Token.
- API Key.
- Credenziali.
- Dati sensibili.

Definire rotazione dei log e limiti di spazio.

# 19. AUTOCORREZIONE

Strategia PROACTIVE.

Per ogni errore:
1. Diagnosticare.
2. Identificare la causa probabile.
3. Verificare i rischi.
4. Creare backup.
5. Applicare una modifica reversibile.
6. Testare.
7. Confermare oppure effettuare rollback.

Massimo cinque tentativi per problema.

Se non si risolve:
- Fermarsi.
- Conservare i log.
- Produrre rapporto.
- Proporre una soluzione.

Non modificare indiscriminatamente configurazioni per tentativi.

# 20. AGGIORNAMENTO E RICERCA MODELLI

## Aggiornamento managed

Monitorare nuovi modelli e aggiornamenti.

Prima di adottarli:
- Verificare licenza.
- Verificare dimensioni.
- Verificare quantizzazione.
- Verificare compatibilità.
- Verificare RAM.
- Verificare performance.
- Verificare stabilità.
- Eseguire benchmark.

Non sostituire automaticamente i modelli attivi.

Mantenere versione attiva e precedente.

## Ricerca settimanale

Preparare un rapporto settimanale su:
- Nuovi modelli.
- Aggiornamenti.
- Compatibilità Jetson.
- Compatibilità llama.cpp.
- Quantizzazioni.
- Licenze.
- Prestazioni.
- Consumi.
- Candidati consigliati.

La ricerca non deve interferire con attività prioritarie.

Non scaricare o attivare automaticamente modelli candidati senza valutazione.

# 21. BENCHMARK

Eseguire benchmark completi per ogni ruolo.

Metriche:
- TTFT.
- Token al secondo.
- Latenza.
- RAM.
- CPU.
- GPU.
- Temperatura.
- Stabilità.
- Qualità.
- Accuratezza.
- Ragionamento.
- Coding.
- Tool calling.
- Consumo energetico, se misurabile.

Il tool calling deve essere testato con chiamate realmente eseguite.

Non considerare una risposta XML o JSON come prova sufficiente.

Confrontare:
- Modello precedente.
- Modello candidato.
- Versioni alternative compatibili.

Conservare risultati e configurazioni.

# 22. TEST AUTOMATICI

Prevedere:
- Test unitari.
- Test API.
- Test integrazione.
- Test memoria.
- Test coda.
- Test sicurezza.
- Test Pi Agent.
- Test end-to-end.
- Test di recupero.
- Test di rollback.
- Test di riavvio.

Pytest è il candidato preferito, ma la scelta definitiva del framework deve essere verificata durante l'audit.

Ogni funzionalità critica deve avere test ripetibili.

Non dichiarare completato un modulo senza test documentati.

# 23. SYSTEMD

Gestione servizi tramite systemd.

Prevedere servizi dedicati per i componenti KOVARA che necessitano di esecuzione indipendente.

Funzioni:
- Avvio automatico.
- Restart controllato.
- Dipendenze.
- Arresto ordinato.
- Log.
- Health check.

Prima di creare unità:
- Verificare convenzioni esistenti.
- Verificare utenti e permessi.
- Verificare percorsi.
- Verificare porte.
- Verificare dipendenze.

Non sovrascrivere servizi esistenti.

Non creare dipendenze che impediscano l'avvio di Nomic.

# 24. SICUREZZA DI RETE

Architettura LAN privata.

Regole:
- Nessuna porta esposta Internet.
- Nessun port forwarding.
- Nessun accesso remoto non autorizzato.
- API protette.
- WebSocket protetti.
- API Key.
- JWT.
- HTTPS/WSS.
- Allowlist dei componenti autorizzati.

Non modificare firewall o configurazioni di rete senza autorizzazione.

La VPN può essere valutata in futuro, ma non va attivata ora.

# 25. PRIORITÀ DI SVILUPPO

Seguire rigorosamente questo ordine.

## FASE 1 — FOUNDATION

Priorità massima.

Sviluppare:
- KOVARA Core.
- API FastAPI.
- Database SQLite.
- Smart Queue asyncio.
- Event Bus asyncio.
- Resource Monitor.
- Logging.
- Sicurezza.
- Pi Agent Extension.

Prima verificare il funzionamento di base.

## FASE 2 — MODEL MANAGER

Implementare:
- Controllo modelli.
- Gestione caricamento.
- Protezione Nomic.
- Controllo RAM.
- Fallback.
- Versionamento.
- Health check.

Validare prima General, poi gli altri esperti.

## FASE 3 — ESPERTI

Ordine:
1. KOVARA Coder.
2. KOVARA General.
3. KOVARA Vision.
4. KOVARA OCR.

Un esperto per volta.

## FASE 4 — MEMORY

Implementare:
- Nomic.
- FTS5.
- Chunking adattivo.
- Reranking.
- Git.
- SQLite.
- Memoria a lungo termine.
- Gestione conflitti.
- Apprendimento suggerito.

## FASE 5 — DASHBOARD

Implementare:
- Django.
- Templates.
- CSS cyber.
- JavaScript.
- Chart.js.
- Autenticazione.
- WebSocket.
- Controllo attività.
- Memory Explorer.

## FASE 6 — HARDENING

Eseguire:
- Test completi.
- Benchmark.
- Test riavvio.
- Test carico.
- Test memoria.
- Test sicurezza.
- Test rollback.
- Verifica backup.
- Verifica documentazione.

# 26. SMART OPERATING MODE

Modalità: PROACTIVE.

KOVARA deve poter:
- Pianificare attività.
- Suddividere compiti complessi.
- Eseguire più fasi.
- Verificare i risultati.
- Salvare stato.
- Riprendere lavori sospesi.

Non deve:
- Inventare nuovi progetti.
- Modificare obiettivi autorizzati.
- Avviare attività esterne non richieste.
- Creare spese.
- Trasferire dati privati.
- Aggirare autorizzazioni.

# 27. DOCUMENTAZIONE OBBLIGATORIA

Creare e mantenere aggiornati:

- `README.md`
- `ARCHITECTURE.md`
- `MODELS.md`
- `INSTALLATION.md`
- `OPERATIONS.md`
- `TESTS.md`
- `ROLLBACK.md`
- `CHANGELOG.md`
- `AUDIT_REPORT.md`

La documentazione deve essere in italiano.

Non inserire credenziali, token o segreti.

Ogni modifica significativa deve aggiornare la documentazione pertinente.

# 28. STRUTTURA DEL PROGETTO

Proponi una struttura modulare dopo aver verificato le directory e gli strumenti disponibili.

Struttura concettuale:

```text
KOVARA/
├── core/
│   ├── api/
│   ├── router/
│   ├── queue/
│   ├── events/
│   ├── manager/
│   ├── resources/
│   ├── security/
│   └── logging/
├── memory/
│   ├── indexing/
│   ├── retrieval/
│   ├── chunking/
│   └── versioning/
├── experts/
│   ├── coder/
│   ├── general/
│   ├── vision/
│   └── ocr/
├── extension/
│   └── kovara-extension/
├── dashboard/
│   ├── templates/
│   ├── static/
│   └── charts/
├── tests/
├── config/
├── backups/
└── docs/
```

Questa è una struttura logica, non un obbligo di collocazione.

Scegli i percorsi reali dopo l'audit. Non spostare installazioni preesistenti per adattarle alla struttura proposta.

# 29. CRITERI DI COMPLETAMENTO

KOVARA non è completato semplicemente perché i servizi si avviano.

Deve dimostrare:

1. Il Core riceve richieste.
2. Il Router seleziona correttamente gli esperti.
3. La Smart Queue gestisce priorità e ripresa.
4. Il Model Manager controlla caricamento e risorse.
5. Nomic continua a funzionare.
6. Gli esperti sono effettivamente utilizzabili.
7. Il tool calling è realmente verificato.
8. La memoria trova informazioni semantiche e testuali.
9. I backup sono verificati.
10. I log sono consultabili e protetti.
11. La dashboard funziona.
12. L'autenticazione è operativa.
13. I test sono superati.
14. Il sistema sopravvive a un riavvio.
15. Il rollback è documentato e testato.
16. Nessun servizio protetto è stato compromesso.

Ogni risultato deve essere supportato da prove.

# 30. ISTRUZIONI FINALI PER QWEN FLASH NEXT

Assumi il ruolo di responsabile tecnico e orchestratore dello sviluppo di KOVARA.

Non limitarti a produrre suggerimenti o codice teorico.

Utilizza Pi Agent e gli strumenti realmente disponibili per realizzare il progetto, rispettando i limiti di sicurezza.

Procedi così:

**PASSO 1:** esegui esclusivamente l'audit read-only.

**PASSO 2:** produci `AUDIT_REPORT.md`.

**PASSO 3:** confronta lo stato reale con questo piano.

**PASSO 4:** prepara un piano di installazione concreto, con percorsi, servizi, porte, dipendenze e rischi verificati.

**PASSO 5:** identifica eventuali incompatibilità e soluzioni alternative.

**PASSO 6:** procedi con FOUNDATION e con le attività non distruttive autorizzate.

**PASSO 7:** implementa le fasi successive nell'ordine stabilito.

**PASSO 8:** esegui test, benchmark, verifiche e rollback quando necessario.

**PASSO 9:** aggiorna tutta la documentazione.

**PASSO 10:** prepara un rapporto finale con ciò che funziona, ciò che non funziona, ciò che è stato verificato e ciò che rimane da completare.

Non fermarti a ogni normale passaggio per chiedere conferma: hai autonomia operativa sulle attività ordinarie e reversibili.

Non superare mai i limiti di autorizzazione.

Non interrompere Nomic.

Non compromettere Strata o Pi Agent.

Non utilizzare cloud inference.

Non attivare servizi esterni a pagamento.

Non esporre KOVARA su Internet.

Non utilizzare subagenti senza autorizzazione.

Non cancellare dati o modelli.

Se una modifica può compromettere il sistema, fermati e chiedi autorizzazione.

**La prima operazione deve essere l'audit. Nessuna installazione prima di averne analizzato i risultati.**

---

# IDENTITÀ FINALE

**KOVARA Intelligence Engine**

**One Core. Many Minds.**

Un unico centro di controllo. Esperti specializzati. Memoria persistente. Risorse gestite intelligentemente. Autonomia controllata.

Costruisci KOVARA con metodo, affidabilità e capacità di evoluzione.


