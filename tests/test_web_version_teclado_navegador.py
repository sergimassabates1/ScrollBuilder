"""Versión nueva sin recarga sola y teclado que no se cierra al repintar, en un navegador real.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from collections.abc import Iterator
from typing import Any

import pytest
from navegador import (
    RunnerFalso,
    carpeta_capturas,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.fixture(scope="module")
def corrida(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp_path = tmp_path_factory.mktemp("version-teclado")
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        yield guion("version_teclado_navegador.js", url, carpeta_capturas(tmp_path), timeout=120)


def test_una_version_nueva_avisa_y_no_recarga_sola(corrida: dict[str, Any]) -> None:
    """Recargar sola dejaba la pantalla sin verse unos segundos."""
    assert corrida["marcaTrasAviso"] == "misma-pagina"
    assert corrida["botones"] == 2  # «Recargar» y ✕
    assert "Recargar" in corrida["avisoTexto"]


def test_el_aviso_dice_que_cambia(corrida: dict[str, Any]) -> None:
    assert "Cambia: Feed, Tablero, Voz y dictado y 1 más" in corrida["avisoTexto"]
    assert "ext/nucleo/cartas.js" in corrida["avisoTitle"]  # el detalle, en el tooltip


def test_el_repintado_no_saca_del_dom_el_cuadro_donde_se_escribe(corrida: dict[str, Any]) -> None:
    """El sondeo repintaba el tablero cada 10 s y el móvil cerraba el teclado."""
    assert corrida["cuadro"]["antes"] is True
    assert corrida["cuadro"]["durante"] == {"enDom": True, "enfocada": True}
    assert (
        corrida["cuadro"]["trasSoltar"]["enDom"] is False
    )  # soltado el cuadro, el repintado pendiente corre
    assert corrida["errores"] == []


def test_con_el_cursor_en_un_cuadro_se_puede_cambiar_de_vista(corrida: dict[str, Any]) -> None:
    """Una notificación o el «atrás» del sistema no pueden quedar esperando a que sueltes el cuadro."""
    assert corrida["navegar"] == {"vista": True}


def test_el_aviso_se_mueve_y_se_descarta(corrida: dict[str, Any]) -> None:
    assert corrida["movido"] == {"dx": -200, "dy": -100}
    assert corrida["trasDescartar"] == 0  # la misma versión no vuelve a avisar
