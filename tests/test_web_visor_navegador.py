"""El visor de visuales en un móvil: los gestos de la app de Fotos, con dedos de verdad.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("visor")
    store = Store(tmp / "t.db")
    with servidor(tmp, store, RunnerFalso(store)) as url:
        return guion("visor_navegador.js", url, carpeta_capturas(tmp), timeout=120)


def test_pellizco_y_doble_toque_amplian(res: dict[str, Any]) -> None:
    assert res["errores"] == []
    assert res["pellizco"]["zoom"] > 1.5
    assert res["moverAmpliada"]["abierto"] and res["moverAmpliada"]["cuenta"] == "1 de 2"
    assert res["dobleVuelve"]["zoom"] == 1
    assert res["dobleAmplia"]["zoom"] == 2.5


def test_la_imagen_ocupa_toda_la_pantalla_y_los_botones_flotan(res: dict[str, Any]) -> None:
    entera = [0, 0, 390, 844]  # una captura de 390x844 (a doble densidad), sin barra que la encoja
    assert res["alAbrir"] == {"imagen": entera, "limpio": False, "opacidad": 1, "detalles": False}
    assert res["solos"] == {"imagen": entera, "limpio": True, "opacidad": 0, "detalles": False}
    assert res["alTocar"] == res["alAbrir"]
    assert res["detalles"]["detalles"] is True
    for texto in ("Pantalla del móvil", "Fíjate en la cabecera", "Abrir aparte"):
        assert texto in res["detalles"]["texto"]
    assert res["detallesFuera"] == res["alAbrir"]
    assert res["atrasDetalles"] == res["alAbrir"]
    assert res["cerradoConX"] is True


def test_en_el_ordenador_clic_fuera_cierra(res: dict[str, Any]) -> None:
    assert res["pcDobleClic"] is True  # el segundo clic del doble clic que la abrió no la cierra
    assert res["pcFotoSola"] is True  # sin nada que contar, solo la X
    assert res["pcZoom"] is True
    assert (res["pcQuieto"], res["pcMueve"]) == (True, False)
    assert res["pcFuera"] is False and res["pcHistorial"] is None
    assert res["pcDebajo"] == 0
    assert res["pcVotoFalla"] is True
    assert res["pcTeclado"] is False  # con el teclado no se esconden
    assert res["pcEscapeDetalles"] == [True, True] and res["pcEscape"] is False


def test_un_toque_deja_solo_la_imagen_y_deslizar_pasa(res: dict[str, Any]) -> None:
    assert res["unToque"]["limpio"] is True
    assert res["pasa"]["cuenta"] == "2 de 2"


@pytest.mark.parametrize("sentido", ["arriba", "abajo"])
def test_arrastrar_arriba_o_abajo_cierra(res: dict[str, Any], sentido: str) -> None:
    assert res["vuelve"]["abierto"] is True  # un tirón corto no cierra
    assert res["aMedias"]["fondo"] < 0.7  # se va viendo lo de debajo
    assert res[sentido]["abierto"] is False


def test_reabrir_los_dedos_no_salta_y_un_html_deja_la_barra(res: dict[str, Any]) -> None:
    assert res["reabrir"]["zoom"] < 1.15
    assert res["html"] == {"limpio": False, "clase": "html"}
    assert res["tocarAlPasar"] == {"limpio": False, "clase": "html"}
    assert res["htmlCerrado"] is True


def test_tirar_de_un_html_lo_cierra_solo_desde_un_extremo(res: dict[str, Any]) -> None:
    tiron = res["tiron"]
    assert tiron["sinRecargar"] == "none"  # el navegador no lo toma por «recargar la página»
    assert tiron["corto"] is True and tiron["fondo"] < 0.7
    assert (tiron["abajo"], tiron["arriba"]) == (False, False)
    assert (tiron["recorre"], tiron["vuelve"]) == (True, True)  # a mitad, el dedo recorre
    assert tiron["desdeElPrincipio"] is False
