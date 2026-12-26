"""Al abrir con la red lenta o rota se ve algo útil: el acceso si no hay sesión, y si `/api/yo` no
responde, un aviso con cómo reintentar.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

import pytest
from navegador import carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize(("ancho", "alto"), [(390, 844), (1280, 800)])
def test_lo_que_se_ve_mientras_se_entra(tmp_path: Path, ancho: int, alto: int) -> None:
    with servidor(tmp_path, Store(tmp_path / "t.db")) as url:
        res = guion(
            "entrada_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[str(ancho), str(alto)],
        )
    assert res == {
        "errores": [],
        "sinSesion": True,
        "entra": True,
        "enLaUrl": False,
        "conSesion": {"cargando": True, "acceso": False},
        "parpadeo": False,
        "error": True,
        "reintenta": True,
        "quitaElAviso": True,
        "colgada": True,
        "saleDeColgada": True,
        "conTrabajador": True,
        "trasSalir": True,
    }


def test_ni_un_401_tardio_ni_abrir_desde_otra_web_echan_a_quien_tiene_sesion(
    tmp_path: Path,
) -> None:
    with servidor(tmp_path, Store(tmp_path / "t.db")) as url:
        res = guion("entrada_tarde_navegador.js", url.rstrip("/"), carpeta_capturas(tmp_path))
    assert res == {
        "errores": [],
        "sigueDentro": True,
        "desdeOtraWeb": {"dentro": True, "porLaCuenta": 0, "seVioElAcceso": False},
        "pintadoSinCookie": {"dentro": True, "porLaCuenta": 0},
        "sinSesion": 1,
    }
