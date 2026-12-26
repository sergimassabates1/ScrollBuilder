"""La ficha de una tarea lista con el cupo lleno dice que espera sitio, en un navegador real, a 390
y 1280 px. Playwright para Node; sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import automaticas
from bandeja.config import Config
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize(
    ("idioma", "frase"),
    [
        ("es", "Espera sitio: van 1 de 1 a la vez"),
        ("en", "Waiting for a slot: 1 of 1 are already running"),
    ],
)
def test_la_ficha_dice_que_espera_sitio(tmp_path: Path, idioma: str, frase: str) -> None:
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
    tarea = {"scope": "web", "owner": "web", "updatedAt": "2026-01-01T00:00:00Z"}
    store.set("tasks", "DEM-1", {**tarea, "status": "frontier", "title": "Carrito"}, None)
    store.set("tasks", "DEM-2", {**tarea, "status": "running", "title": "Pagos"}, None)
    # La que ocupa el único sitio
    store.set("sessions", "s1", {"task": "DEM-2", "createdAt": ahora}, None)
    store.set("runs", "r1", {"session": "s1", "status": "running", "createdAt": ahora}, None)
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "ficha_espera_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=[idioma],
        )
    assert res["errores"] == []
    for ancho in ("390", "1280"):
        r = res["anchos"][ancho]
        assert frase in r["ficha"] and r["desborda"] is False
