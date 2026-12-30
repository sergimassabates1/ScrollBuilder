"""Una petición colgada (móvil dormido, cambio de red) no deja «En directo» con cifras viejas.

Playwright para Node; sin él, se salta."""

from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def test_la_peticion_colgada_se_abandona_y_se_vuelve_a_pedir(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    store.set("scopes", "demo", {"name": "Demo", "type": "company"}, None)
    tarea = {"scope": "demo", "title": "Sacar la web", "owner": "demo-cto", "status": "frontier"}
    store.set("tasks", "D-1", tarea, None)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res = guion("directo_colgada_navegador.js", url, carpeta_capturas(tmp_path), timeout=90)
    assert res["pedidas"] >= 2 and res["resumen"].startswith("0 tareas en marcha")
