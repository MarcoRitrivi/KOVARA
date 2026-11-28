"""Test Resource Monitor: soglie reali, nessuna metrica inventata."""

from core.resources import ResourceMonitor, Snapshot


def test_snapshot_reale_contiene_le_metriche():
    monitor = ResourceMonitor()
    snap = monitor.snapshot()
    data = snap.to_dict()
    for key in ("cpu_percent", "ram_available_mb", "ram_total_mb", "disk_free_mb", "swap_used_mb"):
        assert key in data
    assert snap.ram_total_mb > 0
    # su questo host non esiste una GPU utilizzabile: deve risultare False,
    # non un valore inventato
    assert data["gpu_available"] is False


def test_guard_blocca_ram_insufficiente():
    monitor = ResourceMonitor(min_free_ram_mb=1000)
    snap = Snapshot(ram_available_mb=200, ram_used_mb=700, ram_total_mb=905, disk_free_mb=5000)
    ok, reasons = monitor.guard(snap)
    assert ok is False
    assert any("RAM disponibile" in r for r in reasons)


def test_guard_blocca_ram_oltre_percentuale():
    monitor = ResourceMonitor(min_free_ram_mb=1, max_used_ram_percent=80.0)
    snap = Snapshot(ram_available_mb=50, ram_used_mb=860, ram_total_mb=905, disk_free_mb=5000)
    ok, reasons = monitor.guard(snap)
    assert ok is False
    assert any("RAM usata" in r for r in reasons)


def test_guard_blocca_disco_quasi_pieno():
    monitor = ResourceMonitor(min_free_ram_mb=1, min_free_disk_mb=1000)
    snap = Snapshot(ram_available_mb=400, ram_used_mb=500, ram_total_mb=905, disk_free_mb=300)
    ok, reasons = monitor.guard(snap)
    assert ok is False
    assert any("spazio disco" in r for r in reasons)


def test_guard_ammette_condizioni_sicure():
    monitor = ResourceMonitor(min_free_ram_mb=220, min_free_disk_mb=800)
    snap = Snapshot(ram_available_mb=400, ram_used_mb=500, ram_total_mb=905, disk_free_mb=8000)
    ok, reasons = monitor.guard(snap)
    assert ok is True
    assert reasons == []
