"""El micrófono del móvil con y sin voz activada (SB-617), sobre la app entera: no pregunta nada
técnico, no deja la navegación clavada, pide a quien se está viendo y no tapa nada."""

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from navegador import requiere_playwright
from test_plugins_acoplado_navegador import OidoFalso
from test_web_barra_simple_navegador import _correr

from bandeja import voz_parakeet

pytestmark = requiere_playwright


class OidoLento(OidoFalso):
    """Tarda 6 s en la pasada final: la navegación no puede esperarla."""

    def parcial(
        self, audio: bytes, desde: float, idioma: str | None, final: bool = False
    ) -> dict[str, Any]:
        if final:
            time.sleep(4.5)
        return super().parcial(audio, desde, idioma, final)


@pytest.fixture(
    scope="module", params=[("375x667", "es"), ("390x844", "en")], ids=["375-es", "390-en"]
)
def sin(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[dict[str, Any]]:
    tam, idioma = request.param
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(voz_parakeet, "disponible", lambda: False)  # sin voz elegida, pase lo que pase
        tmp = tmp_path_factory.mktemp("sin_voz")
        yield _correr(tmp, idioma, "micro_voz_navegador.js", mas=["sin", tam, idioma])


def test_sin_voz_se_escribe_sin_grabar_ni_preguntar(sin: dict[str, Any]) -> None:
    """Si al primer uso salen proveedores y modelos, o se graba sin poder transcribir."""
    assert (sin["sin"]["pedidos"], sin["sin"]["pregunta"], sin["sin"]["voz"]) == (0, False, False)
    assert sin["sin"]["foco"] == "TEXTAREA" and sin["pregunto"] == 0
    assert sin["sin"]["linea"] in (
        "Para dictar, activa la vozActivar",
        "To dictate, turn voice onTurn on",
    )
    assert any(s["title"].startswith("Sin voz") for s in sin["sesiones"])
    assert sin["activar"]["voz"] and not sin["activar"]["hoja"]
    assert sin["borrador"] == "un borrador" and sin["errores"] == []


def test_sin_voz_la_navegacion_sigue_y_se_pide_a_quien_se_ve(sin: dict[str, Any]) -> None:
    """Si tras cerrar no se puede cambiar de vista, o con un proyecto abierto se pide a otro."""
    assert sin["navega"] is True
    assert sin["pide"].endswith("Taller Ruiz")


def test_la_hoja_cabe_y_no_tapa(sin: dict[str, Any]) -> None:
    """Si el botón de cerrar queda fuera, los botones son pequeños o «Deshacer» pisa el micrófono."""
    assert sin["hoja"]["dentro"] and sin["hoja"]["equis"] == 1 and sin["hoja"]["chips"] >= 44
    assert sin["barraAbajo"] == 0 and sin["invade"] == 0


def test_mas_sin_repetidos_con_lo_prioritario_arriba_y_legible(sin: dict[str, Any]) -> None:
    """Si «Objetivos» sale además de «Proyectos», el punto es cuadrado o el texto no se lee."""
    assert not {"Objetivos", "Objectives", "Goals"} & set(sin["mas"]["filas"])
    assert sin["mas"]["interruptor"] is False and sin["mas"]["ve"]
    assert sin["mas"]["arriba"] >= 1
    assert sin["punto"] == ["50%", "0px"]
    assert {k: v for k, v in sin["contraste"].items() if v < 4.5} == {}


@pytest.mark.parametrize(("tam", "idioma"), [("375x667", "es"), ("390x844", "en")])
def test_con_voz_cerrar_acaba_el_dictado_por_cualquier_via(
    tmp_path: Path, tam: str, idioma: str
) -> None:
    """Si mientras se transcribe la app se queda en el Feed, o se pierde lo dictado."""
    r = _correr(
        tmp_path,
        idioma,
        "micro_voz_navegador.js",
        oido=OidoLento(),
        mas=["con", tam, idioma],
    )
    assert r["salidas"] == {"cerrar": True, "escape": True, "directo": True}
    assert r["vivas"] == 0 and "corto" in r["escrito"] and r["errores"] == []
    assert r["hoja"]["dentro"] and r["hoja"]["equis"] == 1 and not r["hoja"]["tapado"]
