"""Una conversación sin proyecto se elige en «Nueva conversación» y se manda con `scope` vacío.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def test_conversacion_nueva_sin_proyecto(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res: dict[str, Any] = guion(
            "sin_proyecto_navegador.js", url, carpeta_capturas(tmp_path), timeout=60
        )
    assert res["chips"] == ["Demo", "Ver más"] and res["enVerMas"] == ["Sin proyecto"]
    assert res["marcados"] == ["Sin proyecto"]
    assert "no carga ningún proyecto" in res["texto"]
    assert res["cuerpo"]["scope"] == "" and "task" not in res["cuerpo"]
    assert res["errores"] == []
