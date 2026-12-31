"""Fechas e imágenes que aún se perdían al conversar, en un navegador real. Playwright para Node
(`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, guion, png, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def test_ni_la_fecha_ni_la_imagen_se_pierden(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    anio = date.today().year + 1
    pospuesta = date.today() + timedelta(days=30)  # solo se puede posponer hasta un año
    for tid in ("T-1", "T-2"):
        tarea = {"title": tid, "scope": "demo", "owner": "yo", "status": "frontier"}
        store.set("tasks", tid, {**tarea, "due": f"{anio}-11-30"}, None)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        carpeta = carpeta_capturas(tmp_path)
        png(carpeta / "captura.png", 3, 96, 64)
        res: dict[str, Any] = guion(
            "sin_perder_navegador.js",
            url,
            carpeta,
            extra=[str(carpeta / "captura.png"), str(anio), pospuesta.isoformat()],
            timeout=150,
        )
    assert res["reintento"] == f"{anio}-10-31", res
    assert res["inicio"] == f"{anio}-04-01", res
    assert (res["chips"], res["adjuntos"]) == (1, 1), res
    tid, hasta = res["pospuesta"]
    assert (
        tid in res["fila"] and f"{pospuesta.day}/{pospuesta.month}/{pospuesta.year}" in res["fila"]
    ), res
    assert "La tarea cambió desde que la miraste" in res["fila"], res
    assert hasta == pospuesta.isoformat(), res
    assert res["errores"] == []
