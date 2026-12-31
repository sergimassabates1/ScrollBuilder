"""El cargador en un navegador: centrado al abrir y al estrenar versión; con datos ya a la vista, arriba.

Si algo se rompe aquí, la persona ve una pantalla vacía o la barra azul de antes mientras espera.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("ancho", [390, 1280])
def test_cargador(tmp_path: Path, ancho: int) -> None:
    store = Store(tmp_path / "t.db")
    store.set("sessions", "s1", {"scope": "demo", "title": "Conversación A"}, None)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res = guion("cargador_navegador.js", url, carpeta_capturas(tmp_path), extra=[str(ancho)])
    assert res["errores"] == []
    assert res["arranque"] == {"texto": "Cargando…", "centrado": True, "visibles": 1}
    arriba = {"texto": "Actualizando…", "arriba": True, "visibles": 1, "caja": False}
    assert (res["datos"], res["centro"]) == (arriba, 0)
    assert not res["barra"] and res["dejaTocar"]
    assert res["trasDatos"] == 0
    assert res["hilo"] == {"texto": "Cargando…", "centrado": True, "visibles": 1}
    assert res["ajustes"] == 0
    assert res["reinicio"] == [
        "Scroll Builder se está reiniciando, normalmente para actualizarse. Tu PC sigue encendido."
    ]
    assert res["trasQuedarse"] == [False, None]
    assert res["recarga"] == {"texto": "Actualizando…", "centrado": True, "visibles": 1}
    assert res["paginaNueva"] == {"texto": "Actualizando…", "centrado": True, "visibles": 1}


def test_una_copia_que_tarda_en_leerse_no_adelanta_actualizando(tmp_path: Path) -> None:
    """Si avisa antes de un segundo, una apertura normal estrena un cargador que parpadea."""
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res = guion("cargador_copia_lenta_navegador.js", url, carpeta_capturas(tmp_path))
    assert res["errores"] == []
    assert res["trasMs"] >= 1000
