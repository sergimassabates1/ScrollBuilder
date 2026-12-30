"""El panel del micrófono cuando algo se cruza: borrador, «X» mientras transcribe, respuestas tardías y
dictados que esperan al PC. Navegador real."""

from pathlib import Path
from typing import Any

import pytest
from navegador import requiere_playwright
from test_plugins_acoplado_navegador import OidoFalso
from test_web_barra_simple_navegador import _correr

pytestmark = requiere_playwright


@pytest.fixture(scope="module")
def cruces(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp: Path = tmp_path_factory.mktemp("cruces")
    r = _correr(tmp, "es", "micro_revision_navegador.js", oido=OidoFalso())
    assert r["errores"] == []
    return r


def test_con_un_borrador_no_se_graba_encima_sin_verlo(cruces: dict[str, Any]) -> None:
    """Si la nota nueva sale pegada a un borrador que la onda tapaba, y a su proyecto."""
    assert cruces["borrador"] == {"voz": "reposo", "seVe": True, "texto": "borrador de antes"}


@pytest.mark.parametrize("caso", ["parado", "enviado"])
def test_la_x_cancela_mientras_transcribe(cruces: dict[str, Any], caso: str) -> None:
    """Si tras la «X» la nota sale igual, o se queda como borrador o pendiente."""
    assert cruces["equis"][caso] == {"cerrada": True, "envios": 0, "queda": False, "pendiente": 0}


def test_una_lista_vieja_no_borra_lo_recien_pedido(cruces: dict[str, Any]) -> None:
    """Si la respuesta pedida antes del envío quita la petición nueva del Feed."""
    assert cruces["lista"] == ["la peticion nueva", "la peticion vieja"]


def test_no_ha_terminado_cambia_si_la_conversacion_se_reanuda(cruces: dict[str, Any]) -> None:
    assert cruces["reanudada"] is True


def test_la_x_no_espera_a_un_dictado_anterior_ni_cierra_otro_panel(cruces: dict[str, Any]) -> None:
    """Si la «X» se queda esperando al PC y luego cierra el panel que se abrió después."""
    assert cruces["fondo"] == {"cerrada": True, "sigueAbierta": True}
