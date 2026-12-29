"""Las tareas que esperan algo de la persona, en un navegador real: móvil en español y ordenador en
inglés. Playwright para Node; sin él, se salta."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import i18n
from bandeja.config import Config
from bandeja.extensiones import Extension, Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright
VIEJA = "2026-01-10T12:00:00Z"


@pytest.mark.parametrize(("idioma", "ancho"), [("es", "390"), ("en", "1280")])
def test_se_ve_en_el_feed_y_se_desbloquea_desde_ahi(
    tmp_path: Path, idioma: str, ancho: str
) -> None:
    """Si la carta no se pinta o sus botones no llegan, Claude sigue parado sin que se sepa."""
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "idioma": idioma,
            "proyectos": {"demo": {"repo": str(tmp_path), "name": "Tienda online"}},
        }
    )
    store.set("scopes", "demo", {"name": "Tienda online", "type": "company"}, None)
    store.set("config", "main", {"focus": ["demo"]}, None)
    base = {"scope": "demo", "owner": "yo", "status": "frontier", "createdAt": VIEJA}
    tareas: dict[str, dict[str, Any]] = {
        "D-1": {
            "title": "Elegir el nombre de la tienda",
            "desc": "Hay dos nombres libres.\n\nSin uno no se puede publicar la web.",
        },
        "D-2": {"title": "Comparar los precios de tres proveedores"},
    }
    for tid, t in tareas.items():
        store.set("tasks", tid, {**base, **t}, None)
        ia = {"title": f"Sigue a {tid}", "owner": "demo-cto", "status": "pending"}
        store.set("tasks", f"IA-{tid}", {**base, **ia, "blockedBy": [tid]}, None)
    for n in range(3, 10):
        store.set("tasks", f"D-{n}", {**base, "title": f"Tarea suelta {n}"}, None)
    previo = i18n.idioma()
    i18n.fijar(idioma)
    try:
        registro = Registro([extension(cfg)])
        with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
            res = guion(
                "esperan_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=120,
                extra=[idioma, ancho],
            )
    finally:
        i18n.fijar(previo)
    assert res["errores"] == [] and not res["desbordaba"]
    assert res["posts"] == 3 and res["filas"] == 7 and res["abre"]
    assert "Hay dos nombres libres." in res["texto"]
    esperado = "7 cosas más te esperan" if idioma == "es" else "7 more things are waiting"
    assert esperado in res["textoJuntas"]
    assert res["hecho"] == 200 and res["claude"] == 200 and res["luego"] == 200
    hecha, dada = store.get("tasks", "D-1"), store.get("tasks", "D-2")
    assert hecha and hecha["data"]["status"] == "done"
    assert dada and dada["data"]["owner"] != "yo"


def test_con_otro_lanzador_no_se_ofrece_darsela_a_claude(tmp_path: Path) -> None:
    """El botón acabaría en un «no disponible»: las tareas las lanza una extensión."""
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "proyectos": {"demo": {"repo": str(tmp_path), "name": "Tienda online"}},
        }
    )
    store.set("scopes", "demo", {"name": "Tienda online", "type": "company"}, None)
    store.set("config", "main", {"focus": ["demo"]}, None)
    tarea = {"scope": "demo", "owner": "yo", "status": "frontier", "title": "Elegir el nombre"}
    store.set("tasks", "D-1", {**tarea, "createdAt": VIEJA}, None)
    registro = Registro([extension(cfg), Extension(nombre="otro", lanza_tareas=True)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion(
            "esperan_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=["es", "390", "ajeno"],
        )
    assert res == {"errores": [], "hecho": 1, "claude": 0}
