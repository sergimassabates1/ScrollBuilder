"""Al quitar de la hoja lo ya enviado, el dictado en marcha solo se desplaza. Navegador real."""

from pathlib import Path

from navegador import requiere_playwright
from test_plugins_acoplado_navegador import OidoFalso
from test_web_barra_simple_navegador import _correr

pytestmark = requiere_playwright


def test_quitar_lo_enviado_no_congela_el_dictado_que_empieza_igual(tmp_path: Path) -> None:
    """Si quitar «Llama a Ana.» se toma por una edición de «Llama a Pedro.», lo provisional ya no se corrige."""
    r = _correr(tmp_path, "es", "micro_quitado_navegador.js", oido=OidoFalso())
    assert r["errores"] == []
    assert r["antes"] == "Llama a Ana. Llama a Pedro."
    assert r["quitado"] == "Llama a Pedro."
    assert r["despues"] == "Llama a Pedro Gómez."
