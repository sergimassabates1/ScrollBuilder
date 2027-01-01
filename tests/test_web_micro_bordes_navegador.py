"""Dictando en el panel del Feed: el chat no queda tapado y, si caduca la sesión, se suelta el micro."""

from pathlib import Path

import pytest
from navegador import requiere_playwright
from test_plugins_acoplado_navegador import OidoFalso
from test_web_barra_simple_navegador import _correr

pytestmark = requiere_playwright


@pytest.mark.parametrize("tam", ["375x667", "1280x800"])
def test_ni_tapa_el_chat_ni_sigue_grabando_sin_sesion(tmp_path: Path, tam: str) -> None:
    """Si falla, no se puede enviar en el chat mientras se dicta, o se graba desde la pantalla de
    entrada con los nombres de los proyectos a la vista."""
    at = "2027-01-01T10:00:00Z"
    sesion = {"title": "Carta", "scope": "demo", "createdAt": at, "updatedAt": at}
    r = _correr(
        tmp_path,
        "es",
        "micro_bordes_navegador.js",
        oido=OidoFalso(),
        mas=[tam, "s-carta"],
        docs=(("sessions", "s-carta", sesion),),
    )
    assert r["errores"] == []
    for caso in ("chat", "largo"):
        f = r[caso]
        assert f["botones"] >= 3 and f["tapados"] == [], caso
        assert f["dentro"] and f["vivas"] == 1, caso
    assert r["fuera"] == {"vivas": 0, "abierto": False, "panel": 0}
    for caso, texto in (("vuelve", "antes-de-caducar"), ("recarga", "antes-de-recargar")):
        hallado = [r[caso]["borrador"], *r[caso]["aparte"]]
        assert sum(texto in x for x in hallado) == 1, (caso, hallado)
    assert r["apuntado"] == 0
