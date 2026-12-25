"""Una opinión no se pierde al recargar o sin conexión mientras el 👎 se guarda.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

import pytest
from navegador import RunnerFalso, config, guion, requiere_playwright, servidor

from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize(("ancho", "alto"), [(390, 844), (1280, 800)])
def test_la_opinion_en_cola_llega_entera(tmp_path: Path, ancho: int, alto: int) -> None:
    store = Store(tmp_path / "t.db")
    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion(
            "opinion_cola_navegador.js",
            url,
            Path(str(ancho)),
            extra=[str(alto), "ana", "paquete"],
        )
    assert res == {
        "errores": [],
        "lenta": ["dislike", "Más contraste"],
        "cortada": ["dislike", "Falta el menú"],
        "cambia": ["like", ""],
        "quita": None,
    }
