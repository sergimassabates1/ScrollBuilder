"""Los tres campos de fecha con el calendario real de Chrome: elegido o tecleado, no se pierde al
recargar, y a medias no se guarda. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("ancho", [390, 1280])
def test_la_fecha_elegida_o_tecleada_no_se_pierde(tmp_path: Path, ancho: int) -> None:
    store = Store(tmp_path / "t.db")
    hoy = date.today()
    previa = f"{hoy.year + 1}-11-30"
    tecleada = (hoy + timedelta(days=40)).isoformat()
    for campo in ("start", "due", "otra"):
        for caso in ("elegir", "entera", "medias", "salir", "teclado"):
            tarea: dict[str, Any] = {
                "title": f"Tarea {campo} {caso}",
                "scope": "demo",
                "owner": "yo",
                "status": "frontier",
            }
            if campo != "otra" and caso == "medias":
                tarea[campo] = previa
            store.set("tasks", f"T-{campo}-{caso}".upper(), tarea, None)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res: dict[str, Any] = guion(
            "calendario_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[str(ancho), tecleada],
            timeout=240,
        )
    assert res["errores"] == [], res
    for campo, clave in (("start", "start"), ("due", "due"), ("otra", "snoozeUntil")):
        docs = {
            caso: store.get("tasks", f"T-{campo}-{caso}".upper())
            for caso in ("elegir", "entera", "medias", "salir")
        }
        guardado = {c: d["data"].get(clave) for c, d in docs.items() if d}
        # la versión dice cuántas veces se escribió: una, o ninguna a medias
        veces = {c: d["version"] - 1 for c, d in docs.items() if d}
        assert veces == {"elegir": 1, "entera": 1, "medias": 0, "salir": 1}, (campo, veces, res)
        r = res[campo]
        # elegir en el calendario guarda al momento, sin esperar a salir ni a recargar
        assert r["elegir"] == 1, (campo, res)
        assert r["entera"] == 0, (campo, res)  # tecleando no se envía nada
        if campo != "otra":  # abierto con el teclado
            teclado = store.get("tasks", f"T-{campo}-teclado".upper())
            assert r["teclado"] == 1 and teclado and teclado["version"] == 2, (campo, res)
        assert guardado["elegir"] and guardado["salir"], (campo, guardado)
        assert str(guardado["entera"]).startswith(tecleada), (campo, guardado)
        assert guardado["medias"] == (None if campo == "otra" else previa), (campo, guardado)
