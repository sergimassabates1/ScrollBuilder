"""El modelo de una tarea y la subida a Opus en un navegador real, a 390 y 1280 px.
Playwright para Node; sin él, se salta."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import automaticas, modelo_tarea
from bandeja.config import Config
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_se_elige_el_modelo_de_una_tarea_y_la_subida(tmp_path: Path, idioma: str) -> None:
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "idioma": idioma,
            "proyectos": {"web": {"repo": str(tmp_path), "name": "Tienda online"}},
        }
    )
    automaticas.guardar(
        store, proyectos=["web"], a_la_vez=1, limite=70, if_version=0, conocidos=cfg.scopes
    )
    tarea = {"scope": "web", "owner": "web", "status": "frontier", "title": "Carrito"}
    store.set("tasks", "DEM-1", {**tarea, "updatedAt": "2026-01-01T00:00:00Z"}, None)
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "modelo_tarea_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=150,
            extra=[idioma],
        )
    assert res["errores"] == []
    for ancho in ("390", "1280"):
        r = res["anchos"][ancho]
        assert r["desbordaFicha"] is False and r["desbordaAjustes"] is False
        textos = r["opus"] + r["ajustes"]
        if idioma == "es":
            assert "Siempre este para esta tarea." in textos
            assert "reintentar con Opus" in textos and "de más prioridad" in textos
        else:
            assert "Always this one for this task." in textos
            assert "retry with Opus" in textos and "highest priority" in textos
    assert modelo_tarea.leer(store) == modelo_tarea.Eleccion({}, 0)
