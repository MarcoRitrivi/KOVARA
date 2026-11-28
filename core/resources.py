"""Resource Monitor (master plan §13).

Metriche misurate solo se realmente accessibili: psutil per CPU/RAM/swap/disco su
questo host. Per la Jetson (GPU, temperatura, CUDA) non esiste un canale di
misura senza accesso SSH: viene dichiarato 'unavailable', non inventato.

Politica adattiva: stabilità > qualità > velocità.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

import psutil

log = logging.getLogger("kovara.resources")


@dataclass
class Snapshot:
    ts: float = field(default_factory=time.time)
    cpu_percent: float = 0.0
    ram_used_mb: float = 0.0
    ram_available_mb: float = 0.0
    ram_total_mb: float = 0.0
    swap_used_mb: float = 0.0
    disk_free_mb: float = 0.0
    gpu_available: bool = False
    temperature_c: float | None = None

    def to_dict(self) -> dict:
        return {
            "ts": self.ts,
            "cpu_percent": round(self.cpu_percent, 1),
            "ram_used_mb": round(self.ram_used_mb, 1),
            "ram_available_mb": round(self.ram_available_mb, 1),
            "ram_total_mb": round(self.ram_total_mb, 1),
            "swap_used_mb": round(self.swap_used_mb, 1),
            "disk_free_mb": round(self.disk_free_mb, 1),
            "gpu_available": self.gpu_available,
            "temperature_c": self.temperature_c,
        }


class ResourceMonitor:
    def __init__(
        self,
        min_free_ram_mb: int = 220,
        max_used_ram_percent: float = 88.0,
        min_free_disk_mb: int = 800,
        watch_path: Path | None = None,
    ) -> None:
        self.min_free_ram_mb = min_free_ram_mb
        self.max_used_ram_percent = max_used_ram_percent
        self.min_free_disk_mb = min_free_disk_mb
        self.watch_path = watch_path or Path.home()

    def snapshot(self) -> Snapshot:
        vm = psutil.virtual_memory()
        sw = psutil.swap_memory()
        disk = psutil.disk_usage(str(self.watch_path))
        temps: float | None = None
        try:
            raw = psutil.sensors_temperatures()
            for entries in (raw or {}).values():
                if entries:
                    temps = round(entries[0].current, 1)
                    break
        except (AttributeError, OSError):
            temps = None
        return Snapshot(
            cpu_percent=psutil.cpu_percent(interval=None),
            ram_used_mb=vm.used / 1e6,
            ram_available_mb=vm.available / 1e6,
            ram_total_mb=vm.total / 1e6,
            swap_used_mb=sw.used / 1e6,
            disk_free_mb=disk.free / 1e6,
            gpu_available=False,
            temperature_c=temps,
        )

    def guard(self, snap: Snapshot | None = None) -> tuple[bool, list[str]]:
        """Verifica prima di caricare/invocare un esperto (§13)."""
        snap = snap or self.snapshot()
        reasons: list[str] = []
        if snap.ram_available_mb < self.min_free_ram_mb:
            reasons.append(
                f"RAM disponibile {snap.ram_available_mb:.0f} MB < soglia {self.min_free_ram_mb} MB"
            )
        if snap.ram_total_mb and (snap.ram_used_mb / snap.ram_total_mb) * 100 > self.max_used_ram_percent:
            reasons.append(f"RAM usata oltre {self.max_used_ram_percent:.0f}%")
        if snap.disk_free_mb < self.min_free_disk_mb:
            reasons.append(
                f"spazio disco {snap.disk_free_mb:.0f} MB < soglia {self.min_free_disk_mb} MB"
            )
        return (not reasons), reasons
