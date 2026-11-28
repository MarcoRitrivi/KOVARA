/**
 * kovara-extension — estensione locale di Pi Agent per KOVARA Core.
 *
 * Delega a KOVARA Core tramite API HTTP. NON esegue shell, NON modifica file,
 * NON avvia servizi: Pi Agent resta responsabile degli strumenti già autorizzati.
 *
 * Configurazione (variabili d'ambiente, nessun segreto nel codice):
 *   KOVARA_CORE_URL  URL fissa voluta dall'operatore. Se assente il trasporto e'
 *                    auto-rilevato: https://<host>:<port> quando esiste il CA locale
 *                    (data/tls/kovara-lan.crt), poi http://<host>:<port>
 *   KOVARA_HOST      default 127.0.0.1  (usato solo senza KOVARA_CORE_URL)
 *   KOVARA_PORT      default 8082       (usato solo senza KOVARA_CORE_URL)
 *   KOVARA_API_KEY   chiave generata da scripts/bootstrap.py
 *   KOVARA_SESSION_KEY_FILE  percorso alternativo della chiave di sessione
 *                            (default <cwd>/data/kovara-session.key, 0600)
 *
 * Se KOVARA_API_KEY non e' impostata viene usata la chiave di sessione creata da
 * scripts/pi_session_key.py create. Il file viene usato solo con permessi 0600.
 *
 * Caricamento: copia questa cartella in ~/.pi/agent/extensions/kovara-extension
 * (scripts/install_extension.sh lo fa) oppure avvia con:  pi -e ./extension/kovara-extension/index.ts
 */

import { type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { request as httpsRequest } from "node:https";
import { readFile } from "node:fs/promises";
import { readFileSync, statSync } from "node:fs";
import { resolve } from "node:path";

/**
 * Trasporto: l'operatore puo' imporne uno con KOVARA_CORE_URL. Altrimenti i candidati
 * sono provati con GET /health (che non richiede chiave), https per primo quando esiste
 * il CA locale. Stesso ordine usato da Settings.client_targets() degli script KOVARA.
 * La scelta viene ricordata per la sessione e riesaminata se una chiamata fallisce.
 */
function explicitUrl(): string {
  return (process.env.KOVARA_CORE_URL ?? "").trim().replace(/\/$/, "");
}

function candidateUrls(): string[] {
  const host = process.env.KOVARA_HOST ?? "127.0.0.1";
  const port = process.env.KOVARA_PORT ?? "8082";
  const list: string[] = [];
  if (tlsCaFile()) list.push(`https://${host}:${port}`);
  list.push(`http://${host}:${port}`);
  return list;
}

let resolvedBase: string | null = null;
let lastProbe: { attempts: string[]; chosen: string | null } = { attempts: [], chosen: null };

/**
 * Certificato da usare come CA quando il Core serve HTTPS con certificato autoprodotto.
 * Node non lo legge dall'ambiente dopo l'avvio (NODE_EXTRA_CA_CERTS vale solo all'avvio),
 * quindi il percorso viene risolto qui e passato richiesta per richiesta.
 */
function tlsCaFile(): string | null {
  const candidate =
    process.env.KOVARA_TLS_CA_FILE ?? resolve(process.cwd(), "data", "tls", "kovara-lan.crt");
  try {
    if (statSync(candidate).isFile()) return candidate;
  } catch {
    // nessun certificato locale
  }
  return null;
}

function httpsJson(
  url: URL,
  headers: Record<string, string>,
  body: string | undefined,
  timeoutMs: number,
  method?: "GET" | "POST",
): Promise<{ status: number; data: any }> {
  return new Promise((resolvePromise, reject) => {
    const options: any = {
      hostname: url.hostname,
      port: url.port ? Number(url.port) : 443,
      path: url.pathname + url.search,
      // Il metodo viene dalla chiamata, non dalla presenza del body:
      // POST senza body (es. /memory/search?query=…) e' legittima nel Core
      method: method ?? (body === undefined ? "GET" : "POST"),
      headers,
      timeout: timeoutMs,
    };
    const caFile = tlsCaFile();
    if (caFile) options.ca = readFileSync(caFile);
    const req = httpsRequest(options, (res) => {
      let raw = "";
      res.setEncoding("utf8");
      res.on("data", (chunk: string) => {
        raw += chunk;
      });
      res.on("end", () => {
        let data: any = {};
        try {
          data = JSON.parse(raw);
        } catch {
          data = { raw };
        }
        resolvePromise({ status: res.statusCode ?? 0, data });
      });
    });
    req.on("timeout", () => req.destroy(new Error(`timeout dopo ${timeoutMs} ms`)));
    req.on("error", (error) => {
      const message = error instanceof Error ? error.message : String(error);
      if (/self[- ]signed|certificate|CA/i.test(message)) {
        reject(new Error(
          `${message} — certificato KOVARA non verificato: mettere il CA in KOVARA_TLS_CA_FILE ` +
            `(default data/tls/kovara-lan.crt, generato con scripts/make_tls_cert.py)`,
        ));
        return;
      }
      reject(error);
    });
    if (body !== undefined) req.write(body);
    req.end();
  });
}

function sessionKeyFile(): string {
  return process.env.KOVARA_SESSION_KEY_FILE ?? resolve(process.cwd(), "data", "kovara-session.key");
}

/**
 * Chiave API: prima l'ambiente, poi il file di sessione 0600.
 * Il percorso viene risolto a ogni chiamata (non all'import) cosi e' verificabile.
 * Esportato per la prova reale con node, senza caricare Pi.
 */
export function resolveApiKey(): { key: string; source: "env" | "file" } | null {
  const fromEnv = (process.env.KOVARA_API_KEY ?? "").trim();
  if (fromEnv) return { key: fromEnv, source: "env" };
  const file = sessionKeyFile();
  try {
    const info = statSync(file);
    if (info.mode & 0o077) return null; // permessi piu' larghi di 0600: non usata
    const value = readFileSync(file, "utf8").trim();
    if (value) return { key: value, source: "file" };
  } catch {
    // nessun file di sessione: comportamento identico a prima
  }
  return null;
}

/** La chiave viene risolta a ogni chiamata: una sessione creata dopo l'avvio di Pi
 * viene usata subito, senza /reload. */
function apiKey(): string {
  return resolveApiKey()?.key ?? "";
}

const KINDS = ["code", "general", "vision", "web", "ocr", "embeddings", "image"] as const;

// Limite del Core sugli image_b64 (settings.image_max_mb, default 8 MB). Dichiarato qui
// per fallire con un motivo leggibile invece che con un 400 opaco.
const IMAGE_MAX_BYTES = 8 * 1024 * 1024;

/**
 * Lettura di un file locale per kovara_memory_store. Esportata per essere provata
 * con node senza caricare Pi (alla prima esecuzione falliva: readFile non importato).
 */
export async function readLocalFile(path: string): Promise<string> {
  return await readFile(path, "utf8");
}

/**
 * Lettura di un'immagine LOCALE del nodo Pi, restituita in base64.
 * Serve per leggere uno screenshot generato qui senza copiarlo sul nodo Core:
 * il Core vede SOLO il base64 (image_b64) e lo valida (formato reale, dimensione).
 * Esportata per essere provata con node senza caricare Pi.
 */
export async function readLocalImage(path: string): Promise<{ b64: string; bytes: number }> {
  const data = await readFile(path);
  if (data.byteLength > IMAGE_MAX_BYTES) {
    throw new Error(
      `${path}: ${data.byteLength} byte superano il limite del Core (${IMAGE_MAX_BYTES} byte)`,
    );
  }
  return { b64: data.toString("base64"), bytes: data.byteLength };
}

/**
 * Corpo della POST /tasks. Esportato e puro per essere provato con node senza
 * caricare Pi. Regola verificata: i parametri di generazione (steps, cfg_scale,
 * width, height, seed, count, negative_prompt) viaggiano SOLO se dichiarati,
 * Regola verificata: i parametri di generazione (steps, cfg_scale, width, height, seed,
 * count, negative_prompt) viaggiano SOLO se dichiarati, cosi' quando mancano sono il Core
 * a dichiarare i propri default nel risultato.
 * Regola verificata anche per max_tokens: se il client non lo dichiara, il corpo NON lo
 * contiene e decide il Core il budget del kind (kind="web" -> 1200, misurato: sotto quel
 * valore un modello con ragionamento esplicito consegna content vuoto).
 */
export function buildTaskBody(params: any): Record<string, unknown> {
  const body: Record<string, unknown> = {
    kind: params.kind,
    prompt: params.prompt,
    expert: params.expert ?? null,
    priority: params.priority ?? 5,
    tools: params.tools ?? null,
    image_path: params.image_path ?? null,
  };
  if (params.max_tokens !== undefined) body.max_tokens = params.max_tokens;
  if (params.image_b64 !== undefined) body.image_b64 = params.image_b64;
  const generativi: Record<string, unknown> = {
    negative_prompt: params.negative_prompt,
    steps: params.steps,
    cfg_scale: params.cfg_scale,
    width: params.width,
    height: params.height,
    seed: params.seed,
    count: params.count,
  };
  for (const [chiave, valore] of Object.entries(generativi)) {
    if (valore !== undefined) body[chiave] = valore;
  }
  return body;
}

type CoreResult = { content: Array<{ type: "text"; text: string }>; details: unknown; isError?: boolean };

function textResult(text: string, details: unknown, isError = false): CoreResult {
  return { content: [{ type: "text", text }], details, isError };
}

async function resolveCoreUrl(): Promise<string | null> {
  const attempts: string[] = [];
  for (const candidate of candidateUrls()) {
    const health = await requestJson(candidate, "/health", { timeoutMs: 4000 });
    if (health.ok) {
      resolvedBase = candidate;
      lastProbe = { attempts, chosen: candidate };
      return candidate;
    }
    attempts.push(`${candidate}: ${health.error ?? `HTTP ${health.status}`}`);
  }
  resolvedBase = null;
  lastProbe = { attempts, chosen: null };
  return null;
}

export async function coreBase(): Promise<string> {
  const explicit = explicitUrl();
  if (explicit) return explicit;
  if (!resolvedBase) await resolveCoreUrl();
  return resolvedBase ?? candidateUrls()[0];
}

/** Descrive il trasporto realmente usato (o i candidati) nei messaggi all'operatore. */
export async function describeCoreUrl(): Promise<string> {
  const explicit = explicitUrl();
  if (explicit) return `${explicit} (KOVARA_CORE_URL)`;
  if (!resolvedBase) await resolveCoreUrl();
  return resolvedBase ?? `nessuno raggiungibile (${candidateUrls().join(", ")})`;
}

export async function requestJson(
  base: string,
  path: string,
  init: { method?: "GET" | "POST"; body?: unknown; timeoutMs?: number } = {},
): Promise<{ ok: boolean; status: number; data: any; error?: string }> {
  const key = apiKey();
  const timeoutMs = init.timeoutMs ?? 120000;
  const body = init.body ? JSON.stringify(init.body) : undefined;

  if (base.startsWith("https://")) {
    // Trasporto cifrato: niente fetch globale (non leggerebbe il CA autoprodotto)
    try {
      const result = await httpsJson(
        new URL(`${base}${path}`),
        {
          "Content-Type": "application/json",
          ...(key ? { "X-API-Key": key } : {}),
        },
        body,
        timeoutMs,
        init.method ?? (body === undefined ? "GET" : "POST"),
      );
      if (result.status < 200 || result.status >= 300) {
        const detail = result.data?.detail ?? result.data?.error ?? `HTTP ${result.status}`;
        return { ok: false, status: result.status, data: result.data, error: String(detail) };
      }
      return { ok: true, status: result.status, data: result.data };
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      return {
        ok: false,
        status: 0,
        data: {},
        error: `KOVARA Core non raggiungibile su ${base}: ${message}`,
      };
    }
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${base}${path}`, {
      method: init.method ?? "GET",
      headers: {
        "Content-Type": "application/json",
        ...(key ? { "X-API-Key": key } : {}),
      },
      body: body,
      signal: controller.signal,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = (data as any)?.detail ?? (data as any)?.error ?? `HTTP ${response.status}`;
      return { ok: false, status: response.status, data, error: String(detail) };
    }
    return { ok: true, status: response.status, data };
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    return {
      ok: false,
      status: 0,
      data: {},
      error: `KOVARA Core non raggiungibile su ${base}: ${message}`,
    };
  } finally {
    clearTimeout(timer);
  }
}

export async function callCore(
  path: string,
  init: { method?: "GET" | "POST"; body?: unknown; timeoutMs?: number } = {},
): Promise<{ ok: boolean; status: number; data: any; error?: string }> {
  const explicit = explicitUrl();
  const base = await coreBase();
  const result = await requestJson(base, path, init);

  if (explicit) return result;

  if (!resolvedBase && result.status === 0) {
    // Nessun trasporto raggiungibile: dichiaro tutti i tentativi, non solo l'ultimo
    result.error = `${result.error}; candidati provati: ${lastProbe.attempts.join(" | ") || base}`;
    result.data = { ...(result.data ?? {}), attempts: lastProbe.attempts, candidates: candidateUrls() };
  } else if (resolvedBase && result.status === 0) {
    resolvedBase = null; // il trasporto e' cambiato: riesaminato alla prossima chiamata
  }
  return result;
}

async function requireKey(): Promise<CoreResult | null> {
  if (apiKey()) return null;
  return textResult(
    "Nessuna chiave API disponibile: KOVARA_API_KEY non impostata e nessun file di sessione " +
      "0600 in " +
      sessionKeyFile() +
      ". Crearlo con scripts/pi_session_key.py create, oppure esportare KOVARA_API_KEY.",
    { core_url: await describeCoreUrl(), session_key_file: sessionKeyFile() },
    true,
  );
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export default function (pi: ExtensionAPI) {
  pi.on("session_start", async (_event, ctx) => {
    const health = await callCore("/health", { timeoutMs: 4000 });
    if (!health.ok) {
      const tried = lastProbe.attempts.length ? ` tentativi: ${lastProbe.attempts.join(" | ")}` : "";
      ctx.ui.notify(`KOVARA: core non raggiungibile (${await describeCoreUrl()})${tried}`, "warning");
    }
  });

  pi.registerTool({
    name: "kovara_health_check",
    label: "KOVARA health",
    description: "Verifica che KOVARA Core sia attivo e riporta le risorse del nodo coordinatore.",
    promptSnippet: "Controlla lo stato di KOVARA Core e le risorse del nodo locale",
    parameters: Type.Object({}),
    async execute() {
      const health = await callCore("/health", { timeoutMs: 8000 });
      if (!health.ok) return textResult(health.error ?? "health fallita", health.data, true);
      const resources = apiKey() ? await callCore("/resources", { timeoutMs: 8000 }) : null;
      const snap = resources?.data?.snapshot;
      const lines = [
        `core: ${health.data.status} v${health.data.version} (uptime ${health.data.uptime_s}s)`,
        `trasporto: ${await describeCoreUrl()}` +
          (explicitUrl() ? "" : ` (auto-rilevato; candidati ${candidateUrls().join(", ")})`),
        snap
          ? `ram disponibili ${Math.round(snap.ram_available_mb)} MB / ${Math.round(snap.ram_total_mb)} MB, ` +
            `cpu ${snap.cpu_percent}%, disco libero ${Math.round(snap.disk_free_mb)} MB` +
            (snap.temperature_c !== null ? `, temp ${snap.temperature_c} C` : "")
          : "risorse non lette (nessuna API key)",
      ];
      return textResult(lines.join("\n"), { health: health.data, resources: resources?.data ?? null });
    },
  });

  pi.registerTool({
    name: "kovara_model_status",
    label: "KOVARA model status",
    description: "Stato reale degli esperti: servizio raggiungibile, modello caricato, corrispondenza.",
    promptSnippet: "Elenca lo stato reale degli esperti KOVARA e dei modelli caricati",
    parameters: Type.Object({
      refresh: Type.Optional(Type.Boolean({ description: "Forza un nuovo probe HTTP" })),
    }),
    async execute(_id, params) {
      const missing = await requireKey();
      if (missing) return missing;
      const result = await callCore(`/experts?refresh=${params.refresh ? "true" : "false"}`, { timeoutMs: 30000 });
      if (!result.ok) return textResult(result.error ?? "probe fallito", result.data, true);
      const experts = result.data.experts as Record<string, any>;
      const lines = Object.entries(experts).map(
        ([name, item]) =>
          `${name}: healthy=${item.healthy} installed=${item.installed} matches=${item.matches}` +
          ` served=${(item.served_models ?? []).join(",") || "-"}${item.last_error ? ` error=${item.last_error}` : ""}`,
      );
      return textResult(lines.join("\n"), experts);
    },
  });

  pi.registerTool({
    name: "kovara_select_expert",
    label: "KOVARA select expert",
    description: "Chiede al Router KOVARA quale esperto verrebbe usato per un tipo di lavoro, con i motivi.",
    promptSnippet: "Valuta con il Router KOVARA quale esperto usare per un compito",
    parameters: Type.Object({
      kind: Type.String({ description: `Tipo di lavoro: ${KINDS.join(", ")}` }),
      expert: Type.Optional(Type.String({ description: "Esperto richiesto esplicitamente" })),
      requires_image: Type.Optional(Type.Boolean({
        description: "true se il lavoro richiede un'immagine: esclude gli esperti solo testuali dalla valutazione",
      })),
    }),
    async execute(_id, params) {
      const missing = await requireKey();
      if (missing) return missing;
      const result = await callCore("/router/preview", {
        method: "POST",
        body: { kind: params.kind, expert: params.expert ?? null, requires_image: params.requires_image ?? false },
        timeoutMs: 30000,
      });
      if (!result.ok) return textResult(result.error ?? "preview fallita", result.data, true);
      const data = result.data;
      const lines = [
        `scelta: ${data.chosen ?? "nessuna"}`,
        data.motivation,
        ...data.candidates.map((c: any) => `  - ${c.expert}: ${c.admissible ? "ok" : "escluso"} (${c.reason})`),
      ];
      return textResult(lines.join("\n"), data);
    },
  });

  pi.registerTool({
    name: "kovara_run_task",
    label: "KOVARA run task",
    description:
      "Invia un task a KOVARA Core. Gli esperti restituiscono solo testo strutturato: nessuna shell, nessun accesso ai file.",
    promptSnippet: "Esegui un compito tramite un esperto KOVARA (testo in ingresso e testo in uscita)",
    promptGuidelines: [
      "kovara_run_task restituisce contenuto e reasoning dell'esperto: le tool call eventualmente proposte non sono eseguite da KOVARA, vanno valutate e replicate da Pi con gli strumenti autorizzati.",
      "Se un compito richiede uno strumento, passalo a kovara_run_task nel parametro tools (formato OpenAI): il modello esperto puo' rispondere con una tool call strutturata che Pi deve poi eseguire davvero.",
      "Per immagini o documenti usa kind=vision o kind=ocr con image_path: gli esperti solo testuali (general, coder) non ricevono immagini.",
      "kind=web e' l'esperto Web Reader per leggere screenshot di pagine web (titoli, etichette, tabelle, valori). Se lo screenshot e' un file di QUESTO nodo usa image_local_path: l'estensione lo legge e lo invia come base64, nessuna copia sul Core. image_path invece e' un file gia' raggiungibile dal Core.",
      "kind=image NON e' un esperto testuale: genera un PNG e non ha fallback (se sd-server non e' raggiungibile il task fallisce, non viene usato MiniCPM). I file finiscono in data/gen-images/ del Core e il risultato riporta path, bytes e sha256: KOVARA non restituisce base64 a Pi.",
    ],
    executionMode: "sequential",
    parameters: Type.Object({
      kind: Type.String({ description: `Tipo di lavoro: ${KINDS.join(", ")}` }),
      prompt: Type.String({ description: "Istruzione per l'esperto" }),
      expert: Type.Optional(Type.String({ description: "Esperto richiesto" })),
      max_tokens: Type.Optional(Type.Number({ description: "Token massimi. Se omesso decide il Core in base al kind (web -> 1200, altri -> 1024)" })),
      priority: Type.Optional(Type.Number({ description: "1-9, 9 massima" })),
      wait: Type.Optional(Type.Boolean({ description: "Attendi il completamento (default true)" })),
      timeout_s: Type.Optional(Type.Number({ description: "Secondi massimi di attesa (default 180)" })),
      tools: Type.Optional(Type.Array(Type.Record(Type.String(), Type.Any()), {
        description:
          "Strumenti da esporre all'esperto in formato OpenAI: [{type:'function',function:{name,description,parameters}}]. KOVARA li inoltra al modello; le eventuali tool call tornano come proposta da eseguire con gli strumenti di Pi.",
      })),
      image_path: Type.Optional(Type.String({
        description:
          "File immagine per kind=vision o ocr: percorso assoluto o relativo alla cartella del Core (default /home/marco/KOVARA). Il Core verifica percorso, formato e dimensione; l'immagine viene letta all'esecuzione del task.",
      })),
      image_local_path: Type.Optional(Type.String({
        description:
          "Screenshot o immagine sul DISCO DI QUESTO NODO (es. /home/marco/test/webread/shots/crop-esperti.png): l'estensione lo legge qui e lo invia al Core come base64 (max 8 MB). Use per kind=web/vision/ocr quando il file non e' accessibile dal Core. Non entrambi con image_path.",
      })),
      negative_prompt: Type.Optional(Type.String({ description: "kind=image: cosa escludere dalla generazione" })),
      steps: Type.Optional(Type.Number({ description: "kind=image: passi di campionamento (il Core usa i suoi default se omesso)" })),
      cfg_scale: Type.Optional(Type.Number({ description: "kind=image: CFG scale" })),
      width: Type.Optional(Type.Number({ description: "kind=image: larghezza in pixel" })),
      height: Type.Optional(Type.Number({ description: "kind=image: altezza in pixel" })),
      seed: Type.Optional(Type.Number({ description: "kind=image: seed per reproducibilita'" })),
      count: Type.Optional(Type.Number({ description: "kind=image: numero di immagini (batch), default 1" })),
    }),
    async execute(_id, params) {
      const missing = await requireKey();
      if (missing) return missing;
      const taskBody = buildTaskBody(params);
      // Immagine locale del nodo Pi: viene letta qui e inviata come base64.
      // Nessuna copia di screenshot sul nodo Core (scelta operatore 2026-11-27).
      if (params.image_local_path) {
        try {
          const img = await readLocalImage(params.image_local_path);
          delete taskBody.image_path;
          taskBody.image_b64 = img.b64;
        } catch (exc) {
          return textResult(
            `lettura immagine locale fallita: ${exc instanceof Error ? exc.message : exc}`,
            { image_local_path: params.image_local_path },
            true,
          );
        }
      }
      const created = await callCore("/tasks", {
        method: "POST",
        body: taskBody,
        timeoutMs: 20000,
      });
      if (!created.ok) return textResult(created.error ?? "creazione task fallita", created.data, true);
      const task = created.data.task;
      if (params.wait === false) {
        return textResult(`task accodato: ${task.id} (stato ${task.status})`, task);
      }

      const deadline = Date.now() + (params.timeout_s ?? 180) * 1000;
      let current: any = task;
      while (Date.now() < deadline) {
        const poll = await callCore(`/tasks/${task.id}`, { timeoutMs: 15000 });
        if (!poll.ok) return textResult(poll.error ?? "consultazione task fallita", poll.data, true);
        current = poll.data.task;
        if (["completed", "failed", "cancelled"].includes(current.status)) break;
        await sleep(1000);
      }

      if (current.status !== "completed") {
        return textResult(
          `task ${current.status} (esperto ${current.expert ?? "?"}): ${current.error ?? "nessun errore registrato"}`,
          current,
          true,
        );
      }
      const result = JSON.parse(current.result ?? "{}");
      const isImage = Array.isArray(result.images);
      const body = [
        `esperto: ${result.expert}`,
        `modello servito: ${result.model_served}`,
        isImage ? "" : `token: ${current.completion_tokens} in ${current.elapsed_ms} ms`,
        `tempo: ${current.elapsed_ms} ms`,
        result.reasoning ? `reasoning: ${result.reasoning}` : "",
        result.degraded
          ? `DEGRADAZIONE DICHIARATA DAL CORE: ${result.degraded} (finish_reason=${result.finish_reason ?? "?"}, reasoning ${String(result.reasoning ?? "").length} caratteri)`
          : "",
        isImage
          ? `generazione: ${JSON.stringify(result.generation ?? {})}`
          : "",
        isImage
          ? (result.images.length
              ? `immagini scritte dal Core (base64 non torna a Pi): ${result.images.map((i: any) => `${i.path} (${i.bytes} byte, sha256 ${String(i.sha256).slice(0, 12)})`).join(" | ")}`
              : "nessuna immagine scritta")
          : (result.content ? `contenuto: ${result.content}` : "contenuto vuoto (reasoning esaurito: aumenta max_tokens)"),
        result.tool_calls?.length
          ? `tool call proposte (NON eseguite da KOVARA): ${JSON.stringify(result.tool_calls)}`
          : "",
      ].filter(Boolean);
      return textResult(body.join("\n"), {
        task_id: current.id,
        expert: result.expert,
        tool_calls: result.tool_calls ?? [],
        degraded: result.degraded ?? null,
        finish_reason: result.finish_reason ?? null,
        ...(isImage ? { images: result.images, generation: result.generation ?? null } : {}),
      });
    },
  });

  pi.registerTool({
    name: "kovara_memory_search",
    label: "KOVARA memory search",
    description:
      "Ricerca ibrida nella memoria KOVARA: Nomic (semantica) + SQLite FTS5 (esatta), fuse reciproco. " +
      "mode dichiara cosa e' stato realmente usato (hybrid | fts_only | none). Se un documento ha piu' versioni, " +
      "il conflitto viene dichiarato: KOVARA non sceglie al posto tuo.",
    promptSnippet: "Cerca nella memoria KOVARA (Nomic + FTS5)",
    parameters: Type.Object({
      query: Type.String({ description: "Testo da cercare" }),
      limit: Type.Optional(Type.Number({ description: "Risultati massimi (default 8, max 40)" })),
    }),
    async execute(_id, params) {
      const missing = await requireKey();
      if (missing) return missing;
      const limit = Math.max(1, Math.min(40, params.limit ?? 8));
      const result = await callCore(`/memory/search?query=${encodeURIComponent(params.query)}&limit=${limit}`, {
        method: "POST",
        timeoutMs: 25000,
      });
      if (!result.ok) {
        return textResult(
          `kovara_memory_search non disponibile: ${result.error ?? "risposta non valida"}`,
          result.data,
          true,
        );
      }
      const payload = result.data as Record<string, unknown>;
      const mode = typeof payload.mode === "string" ? payload.mode : "sconosciuto";
      const results = Array.isArray(payload.results) ? payload.results : [];
      const lines = (results as Record<string, unknown>[]).slice(0, 10).map((item) => {
        const score = item.score_fused ?? "-";
        const heading = item.heading ? ` ${String(item.heading).slice(0, 60)}` : "";
        const snippet = String(item.text ?? "").slice(0, 160).replace(/\s+/g, " ");
        return `${item.rank}. ${item.source} v${item.doc_version}${heading} [${score}] ${snippet}`;
      });
      const conflicts = Array.isArray(payload.conflicts) ? payload.conflicts : [];
      const notes = Array.isArray(payload.notes) ? payload.notes : [];
      const warnings = [
        ...(conflicts.length ? [`CONFLITTI: ${JSON.stringify(conflicts)}`] : []),
        ...(notes.length ? [`NOTE: ${notes.join(" | ")}`] : []),
      ];
      return textResult(
        `mode=${mode} risultati=${results.length}${lines.length ? "\n" + lines.join("\n") : "\n(nessun risultato)"}` +
          (warnings.length ? `\n${warnings.join("\n")}` : ""),
        result.data,
        conflicts.length > 0,
      );
    },
  });

  pi.registerTool({
    name: "kovara_memory_store",
    label: "KOVARA memory store",
    description:
      "Indicizza un documento nella memoria KOVARA (chunking automatico + vettori Nomic + indice FTS5). " +
      "Non sovrascrive nulla: crea una nuova versione e segna la precedente come supersata. " +
      "Passa 'file' (percorso locale) oppure 'text'.",
    promptSnippet: "Indicizza un documento o una nota nella memoria KOVARA",
    parameters: Type.Object({
      source: Type.String({ description: "Provenienza logita (es. docs/OPERATIONS.md o 'nota-2026-11-24')" }),
      file: Type.Optional(Type.String({ description: "File locale da leggere e indicizzare" })),
      text: Type.Optional(Type.String({ description: "Testo da indicizzare (usato se 'file' e' assente)" })),
      kind: Type.Optional(Type.String({ description: "auto | markdown | code | plain (default auto)" })),
    }),
    async execute(_id, params) {
      const missing = await requireKey();
      if (missing) return missing;
      let content = params.text ?? null;
      if (params.file) {
        try {
          content = await readLocalFile(params.file);
        } catch (error) {
          const message = error instanceof Error ? error.message : String(error);
          return textResult(`lettura file fallita: ${message}`, { file: params.file }, true);
        }
      }
      if (!content || !content.trim()) {
        return textResult("servono 'file' o 'text' con contenuto non vuoto", undefined, true);
      }
      const result = await callCore("/memory/documents", {
        method: "POST",
        body: { source: params.source, text: content, kind: params.kind ?? "auto" },
        timeoutMs: 60000,
      });
      if (!result.ok) {
        const detail =
          (result.data as Record<string, unknown> | null)?.detail ?? result.error ?? "risposta non valida";
        return textResult(`kovara_memory_store fallita: ${JSON.stringify(detail)}`, result.data, true);
      }
      const payload = result.data as Record<string, unknown>;
      const doc = (payload.document ?? {}) as Record<string, unknown>;
      const embedded = (payload.embedded ?? {}) as Record<string, unknown>;
      const embedNote = embedded.ok
        ? `vettori: dim ${embedded.dim}`
        : `ATTENZIONE: nessun vettore (${embedded.error}) - ricerca solo testuale`;
      return textResult(
        `indicizzato ${doc.source} v${doc.version} (${doc.kind}) chunk=${payload.chunks} ${embedNote}` +
          (payload.superseded_document ? ` supersata=${payload.superseded_document}` : ""),
        result.data,
        !embedded.ok,
      );
    },
  });
}
