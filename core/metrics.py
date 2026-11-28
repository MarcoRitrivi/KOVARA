"""Metriche e serie storiche per la dashboard (FASE 5, opzione B).

Un solo task asyncio dentro il processo Core: nessun secondo processo residente.
Deviazione dal master plan dichiarata in STATO.md: il piano prevedeva Django, ma
su questo host la RAM libera misurata (345-513 MB) rende un secondo processo il
rischio principale. Questa scelta e' reversibile.

Cosa viene misurato davvero:
- risorse host: psutil via ResourceMonitor, campionate a intervallo fisso e
  persistite in `resource_samples` (retention dichiarata);
- durata e token dei task conclusi: colonne gia' presenti in `tasks`
  (elapsed_ms, prompt_tokens, completion_tokens);
- conteggi di autenticazione: tabella `auth_attempts`;
- benchmark: file JSON scritti da scripts/benchmark_experts.py (TTFT e tok/s
  misurati li', non qui);
- backup: elenco file nella cartella backup (nessuna cancellazione).

Cosa NON viene misurato (dichiarato, mai inventato):
- TTFT live: nessuna risposta in streaming dal Core;
- GPU e temperatura della Jetson: nessun canale di misura senza SSH.
"""

from __future__ import annotations

import asyncio
import json
import logging
import statistics
import time
from collections import deque
from pathlib import Path
from typing import Any

log = logging.getLogger("kovara.metrics")

NOT_MEASURED_LIVE = (
    "TTFT live: il Core non fa streaming, il TTFT misurato esiste solo nei benchmark",
    "GPU: assente su questo host",
    "RAM/temperatura Jetson: nessuna misura senza SSH",
)


def _percentile(values: list[float], pct: float) -> float | None:
    """Percentile con interpolazione lineare (statistica.quantiles)."""
    if not values:
        return None
    if len(values) == 1:
        return round(values[0], 1)
    quantiles = statistics.quantiles(values, n=100, method="inclusive")
    return round(quantiles[min(99, int(pct) - 1)], 1)


def _avg(values: list[float]) -> float | None:
    return round(statistics.fmean(values), 1) if values else None


class MetricsCollector:
    def __init__(
        self,
        db: Any,
        monitor: Any,
        settings: Any,
        hub: Any | None = None,
        benchmark_dir: Path | None = None,
        backup_dir: Path | None = None,
    ) -> None:
        self.db = db
        self.monitor = monitor
        self.settings = settings
        self.hub = hub
        self.benchmark_dir = benchmark_dir or settings.base_dir / "data" / "benchmarks"
        self.backup_dir = backup_dir or settings.backup_dir
        self.interval_s = max(2.0, float(settings.metrics_interval_s))
        self.retention_s = max(600, int(settings.metrics_retention_s))
        self.max_points = max(30, int(settings.metrics_max_points))
        self.enabled = bool(settings.metrics_enabled)
        self._live: deque[dict[str, Any]] = deque(maxlen=self.max_points)
        self._task: asyncio.Task | None = None
        self._ticks = 0
        self.samples_written = 0
        self.rows_pruned = 0
        self.last_error: str | None = None
        self.started_at = time.time()

    # ---------------- ciclo di campionamento ----------------

    async def start(self) -> None:
        if not self.enabled:
            log.info("campionamento metriche disabilitato (metrics_enabled=false)")
            return
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="kovara-metrics")

    async def stop(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def _run(self) -> None:
        while True:
            try:
                await self.sample_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # un errore di misura non deve fermare il Core
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.warning("campionamento metriche fallito: %s", self.last_error)
            await asyncio.sleep(self.interval_s)

    async def sample_once(self, persist: bool = True) -> dict[str, Any]:
        snapshot = self.monitor.snapshot().to_dict()
        self._ticks += 1
        self._live.append(snapshot)
        if persist:
            await self.db.add_resource_sample(snapshot, source="host")
            self.samples_written += 1
            if self._ticks % 60 == 0:
                self.rows_pruned += await self.db.prune_resource_samples(
                    time.time() - self.retention_s
                )
        if self.hub is not None:
            self.hub.note_resources(snapshot)
        return snapshot

    # ---------------- serie risorse ----------------

    async def resource_series(self, window_s: float = 1800.0, max_points: int | None = None) -> dict[str, Any]:
        """Serie per i grafici: dal DB se ci sono campioni, altrimenti da memoria."""
        max_points = max_points or self.max_points
        window_s = max(30.0, min(float(window_s), float(self.retention_s)))
        rows = await self.db.list_resource_samples(since=time.time() - window_s, limit=2000)
        source = "db"
        if not rows:
            rows = [r for r in self._live if r["ts"] >= time.time() - window_s]
            source = "memoria_processo"
        points = self._downsample(rows, window_s, max_points)
        counts = await self.db.count_resource_samples()
        return {
            "window_s": round(window_s, 1),
            "interval_s": self.interval_s,
            "source": source,
            "points": points,
            "samples_stored": counts.get("n", 0),
            "first_sample_ts": counts.get("first_ts"),
            "last_sample_ts": counts.get("last_ts"),
            "retention_s": self.retention_s,
            "collector_enabled": self.enabled,
            "ticks": self._ticks,
            "last_error": self.last_error,
            "not_measured": list(NOT_MEASURED_LIVE),
        }

    def _downsample(self, rows: list[dict[str, Any]], window_s: float, max_points: int) -> list[dict[str, Any]]:
        if not rows:
            return []
        bucket_s = max(self.interval_s, window_s / max(1, max_points))
        out: list[dict[str, Any]] = []
        current_key: int | None = None
        bucket: list[dict[str, Any]] = []

        def flush() -> None:
            if not bucket:
                return
            def vals(field: str) -> list[float]:
                return [b[field] for b in bucket if isinstance(b.get(field), (int, float))]

            out.append({
                "ts": float(min(b["ts"] for b in bucket)),
                "cpu_percent": _avg(vals("cpu_percent")),
                "ram_used_mb": _avg(vals("ram_used_mb")),
                # RAM disponibile: il MINIMO del bucket e' il valore utile per le
                # decisioni di sicurezza: una media nasconderebbe il picco di uso.
                "ram_available_mb": round(min(vals("ram_available_mb")), 1) if vals("ram_available_mb") else None,
                "ram_total_mb": _avg(vals("ram_total_mb")),
                "swap_used_mb": _avg(vals("swap_used_mb")),
                "disk_free_mb": _avg(vals("disk_free_mb")),
                "temperature_c": (round(max(vals("temperature_c")), 1) if vals("temperature_c") else None),
                "samples": len(bucket),
            })

        for row in rows:
            key = int(row["ts"] // bucket_s)
            if current_key is None or key != current_key:
                flush()
                bucket = []
                current_key = key
            bucket.append(row)
        flush()
        return out

    # ---------------- metriche task ----------------

    async def task_series(self, limit: int = 200) -> dict[str, Any]:
        rows = await self.db.list_finished_task_metrics(limit=limit)
        points = []
        for row in rows:
            elapsed_ms = row.get("elapsed_ms")
            completion = row.get("completion_tokens") or 0
            points.append({
                "id": row["id"],
                "kind": row["kind"],
                "expert": row.get("expert"),
                "status": row["status"],
                "model_served": row.get("model_served"),
                "finished_at": row.get("finished_at"),
                "elapsed_ms": elapsed_ms,
                "prompt_tokens": row.get("prompt_tokens"),
                "completion_tokens": row.get("completion_tokens"),
                "tokens_per_s": (
                    round(completion / (elapsed_ms / 1000.0), 1)
                    if elapsed_ms and elapsed_ms > 0 and completion > 0 else None
                ),
                "attempts": row.get("attempts"),
                "error": (row.get("error") or "")[:180] or None,
            })
        return {"count": len(points), "points": points, "limit": limit}

    async def summary(self) -> dict[str, Any]:
        rows = await self.db.list_finished_task_metrics(limit=500)
        counts = await self.db.queue_counts()
        events = await self.db.event_counts(since=time.time() - self.retention_s)
        auth = await self.db.auth_window_stats(window_seconds=3600)
        samples = await self.db.count_resource_samples()

        durations = [r["elapsed_ms"] for r in rows if isinstance(r.get("elapsed_ms"), (int, float)) and r["elapsed_ms"] > 0]
        rates: list[float] = []
        per_expert: dict[str, dict[str, Any]] = {}
        per_kind: dict[str, dict[str, Any]] = {}
        for row in rows:
            name = row.get("expert") or "sconosciuto"
            kind = row.get("kind") or "sconosciuto"
            for bucket, key in ((per_expert, name), (per_kind, kind)):
                entry = bucket.setdefault(key, {"completed": 0, "failed": 0, "durations": [], "tokens": 0})
                entry["completed" if row["status"] == "completed" else "failed"] += 1
                if isinstance(row.get("elapsed_ms"), (int, float)) and row["elapsed_ms"] > 0:
                    entry["durations"].append(row["elapsed_ms"])
                entry["tokens"] += row.get("completion_tokens") or 0
            if row.get("completion_tokens") and row.get("elapsed_ms"):
                rates.append(row["completion_tokens"] / (row["elapsed_ms"] / 1000.0))

        def finish(entry: dict[str, Any]) -> dict[str, Any]:
            durations_ = entry.pop("durations")
            return {
                "completed": entry["completed"],
                "failed": entry["failed"],
                "avg_ms": _avg(durations_),
                "completion_tokens": entry["tokens"],
                "tokens_per_s": (
                    round(entry["tokens"] / (sum(durations_) / 1000.0), 1)
                    if durations_ and sum(durations_) > 0 and entry["tokens"] else None
                ),
            }

        snapshot_obj = self.monitor.snapshot()
        snap = snapshot_obj.to_dict()
        admitted, reasons = self.monitor.guard(snapshot_obj)
        return {
            "window_s": self.retention_s,
            "queue": counts,
            "tasks_finished_analyzed": len(rows),
            "latency_ms": {
                "avg": _avg(durations),
                "p50": _percentile(durations, 50),
                "p95": _percentile(durations, 95),
                "max": round(max(durations), 1) if durations else None,
                "min": round(min(durations), 1) if durations else None,
            },
            "completion_tokens_per_s_avg": _avg(rates),
            "degraded_completed": events.get("task_completed_degraded", 0),
            "events": events,
            "per_expert": {k: finish(v) for k, v in sorted(per_expert.items())},
            "per_kind": {k: finish(v) for k, v in sorted(per_kind.items())},
            "resources": {
                "snapshot": snap,
                "admitted": admitted,
                "reasons": reasons,
                "samples_stored": samples.get("n", 0),
                "first_sample_ts": samples.get("first_ts"),
                "last_sample_ts": samples.get("last_ts"),
            },
            "auth_last_hour": auth,
            "collector": {
                "enabled": self.enabled,
                "interval_s": self.interval_s,
                "ticks": self._ticks,
                "samples_written": self.samples_written,
                "rows_pruned": self.rows_pruned,
                "last_error": self.last_error,
            },
            "not_measured": list(NOT_MEASURED_LIVE),
        }

    # ---------------- benchmark (file scritti da scripts/benchmark_experts.py) ----------------

    def benchmark_runs(self, limit: int = 6) -> dict[str, Any]:
        """Legge gli ultimi JSON di benchmark. Nessun valore inventato: se un campo
        non c'e', e' null."""
        directory = Path(self.benchmark_dir)
        if not directory.exists():
            return {"runs": [], "directory": str(directory), "note": "cartella benchmark assente"}
        files = sorted(
            (p for p in directory.glob("benchmark-*.json") if p.is_file()),
            key=lambda p: p.name,
            reverse=True,
        )[: max(1, limit)]
        runs: list[dict[str, Any]] = []
        for path in files:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                runs.append({"file": path.name, "error": f"lettura fallita: {exc}"})
                continue
            models = []
            for entry in (data.get("models_results") or [])[:8]:
                models.append({
                    "model_id": entry.get("model_id"),
                    "elapsed_s": entry.get("elapsed_s"),
                    "swap_total_ms": entry.get("swap_total_ms"),
                    "ttft_avg_s": (entry.get("ttft_s") or {}).get("avg"),
                    "gen_tok_s": (entry.get("gen_tok_s_server") or {}).get("avg"),
                    "requests": (entry.get("stability") or {}).get("requests"),
                    "errors": (entry.get("stability") or {}).get("errors"),
                })
            runs.append({
                "file": path.name,
                "started_at": data.get("started_at"),
                "trials": data.get("trials"),
                "max_tokens": data.get("max_tokens"),
                "models": data.get("models"),
                "llama_embed_before": data.get("llama_embed_before"),
                "llama_embed_after": data.get("llama_embed_after"),
                "models_results": models,
            })
        return {"runs": runs, "directory": str(directory), "files_found": len(files)}

    # ---------------- backup (elenco, nessuna cancellazione) ----------------

    def backup_inventory(self, limit: int = 15) -> dict[str, Any]:
        directory = Path(self.backup_dir)
        if not directory.exists():
            return {
                "directory": str(directory),
                "files": [],
                "note": "cartella backup assente: nessun backup eseguito fin qui",
            }
        entries: list[dict[str, Any]] = []
        try:
            paths = sorted(directory.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError as exc:
            return {"directory": str(directory), "files": [], "note": f"lettura fallita: {exc}"}
        for path in paths[: max(1, limit)]:
            try:
                st = path.stat()
            except OSError:
                continue
            entries.append({
                "name": path.name,
                "kind": path.suffix.lstrip(".") or "dir",
                "size_kb": round(st.st_size / 1024.0, 1),
                "modified_at": st.st_mtime,
            })
        return {
            "directory": str(directory),
            "files": entries,
            "total_files": len(list(directory.iterdir())),
            "note": "elenco in sola lettura: retention non applicata dal Core",
        }
