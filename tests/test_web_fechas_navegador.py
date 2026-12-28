"""Las fechas tecleadas a mano, en un navegador real. Playwright para Node (`PLAYWRIGHT_NODE`);
sin él, se salta."""

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def test_una_fecha_tecleada_se_envia_una_vez_y_entera(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    tarea = {"title": "Llamar al proveedor", "scope": "demo", "owner": "yo", "status": "frontier"}
    previo = date.today().year + 1
    tarea["due"], fin = f"{previo}-11-30", f"{previo}-10-31"
    store.set("tasks", "T-1", tarea, None)
    fecha = (date.today() + timedelta(days=40)).isoformat()
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        carpeta = carpeta_capturas(tmp_path)
        res: dict[str, Any] = guion(
            "fechas_navegador.js", url, carpeta, extra=[fecha, fin], timeout=120
        )
    assert res["tecleando"] == [] and res["pasada"] == [], res
    assert "tiene que ser futura" in res["aviso"], res
    assert res["fichaTecleando"] == [] and res["ficha"] == [["ficha", fin]], res
    assert res["sinSalir"] == [] and res["alSalir"] == [["posponer", fecha]], res
    assert res["bandeja"] == [200, ["T-1"]], res
    assert res["errores"] == []


def test_la_ficha_no_pisa_una_fecha_cambiada_desde_otro_sitio(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    anio = date.today().year + 1
    propia, ajena = f"{anio}-10-31", f"{anio}-12-15"
    for tid in ("T-1", "T-2"):
        tarea = {"title": tid, "scope": "demo", "owner": "yo", "status": "frontier"}
        store.set("tasks", tid, {**tarea, "due": f"{anio}-11-30"}, None)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        carpeta = carpeta_capturas(tmp_path)
        res: dict[str, Any] = guion(
            "fechas_ajenas_navegador.js", url, carpeta, extra=[propia, ajena], timeout=150
        )
    assert res["sinTocar"] == [] and res["yaGuardada"] == [propia], res
    assert [store.get("tasks", t)["data"]["due"] for t in ("T-1", "T-2")] == [ajena, ajena]
    assert res["errores"] == []
