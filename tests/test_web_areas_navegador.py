"""Las áreas en un navegador: si algo se rompe aquí, la persona no puede saber quién hace qué.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("ancho", [390, 1280])
def test_todas_ficha_y_en_directo_por_areas(tmp_path: Path, ancho: int) -> None:
    store = Store(tmp_path / "t.db")
    zonas = [{"k": "PER", "n": "Personas", "c": "#0ea5e9"}]
    store.set("scopes", "demo", {"name": "Demo", "type": "company", "areas": zonas}, None)
    for rol, nombre in (("cto", "CTO"), ("cpo", "CPO"), ("cos", "Chief of Staff")):
        store.set("roles", f"demo-{rol}", {"name": nombre, "scope": "demo"}, None)
    ahora = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    lane = {"by": "demo-cos", "beatAt": ahora, "note": "Ordenando la semana"}
    for tid, t in {
        "D-1": {"title": "Crear la API de acceso", "owner": "demo-cto", "kind": "build"},
        "D-2": {"title": "Migrar la base de datos", "owner": "demo-cto", "kind": "build"},
        "D-3": {"title": "Entrevistar a tres personas", "owner": "yo", "area": "PER"},
        "D-4": {"title": "Elegir el precio", "owner": "demo-cpo", "kind": "decision"},
        "D-5": {
            "title": "Repartir el trabajo",
            "owner": "demo-cos",
            "status": "running",
            "lane": lane,
        },
    }.items():
        store.set("tasks", tid, {"scope": "demo", "status": "frontier", **t}, None)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res = guion(
            "areas_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=90,
            extra=[str(ancho)],
        )
    assert [t.split() for t in res["resumen"]] == [
        ["Tech", "2"],
        ["Producto", "1"],
        ["Coordinación", "1"],
    ]
    assert res["filtro"] is None  # el de un proyecto cerrado no deja la Bandeja vacía
    assert res["sub"] == "Tech · construir"
    assert res["filtradas"] == 2 and res["zona"] == 0 and res["cabe"]
    assert res["directo"] == ["Coordinación"]
    doc = store.get("tasks", "D-1")
    assert doc and doc["data"]["area"] == "legal"
    assert res["errores"] == []
