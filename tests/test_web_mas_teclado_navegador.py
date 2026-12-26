"""El buscador «Más» con el teclado, en un navegador real.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def test_el_tabulador_llega_a_los_enlaces_del_pie(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res: dict[str, Any] = guion(
            "mas_teclado_navegador.js", url, carpeta_capturas(tmp_path), timeout=90
        )
    enlaces = ["Contar un fallo", "Dar una estrella en GitHub"]
    assert res["adelante"] == {"enlaces": enlaces, "fuera": 0}
    assert res["atras"] == {"enlaces": enlaces, "fuera": 0}
    assert res["repintado"] == {
        "otroNodo": True,
        "dentro": True,
        "texto": "Dar una estrella en GitHub",
    }
    assert res["errores"] == []
