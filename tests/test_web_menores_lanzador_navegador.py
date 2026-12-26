"""Con nada listo, la pantalla dice por qué; los porcentajes en inglés van sin espacio y una ficha
con Opus de serie avisa de que gasta más. En un navegador real (Playwright para Node)."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import automaticas, i18n
from bandeja.config import Config
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_con_nada_listo_la_pantalla_dice_por_que(tmp_path: Path, idioma: str) -> None:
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
    ahora = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    semana = {"utilization": 0.1, "resetsAt": "2099-01-01T00:00:00Z"}
    store.set("uso", "claude", {"windows": {"seven_day": semana}, "at": ahora}, None)
    tarea = {"scope": "web", "owner": "web", "status": "frontier", "later": True}
    for tid, mas in (("DEM-1", {}), ("DEM-2", {"labels": ["tipo:supervision"]})):
        datos = {**tarea, "title": tid, "updatedAt": "2026-01-01T00:00:00Z", **mas}
        store.set("tasks", tid, datos, None)
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "menores_lanzador_navegador.js", url, carpeta_capturas(tmp_path), timeout=150
        )
    i18n.fijar("es")
    assert res["errores"] == []
    if idioma == "es":
        assert "2 aparcadas" in res["vacio"]
        assert "Gasta bastante más" in res["ficha"] and "70 %" in res["franja"]
    else:
        assert "2 set aside" in res["vacio"] or "2 parked" in res["vacio"]
        assert "much more" in res["ficha"] and "70%" in res["franja"] and " %" not in res["franja"]
