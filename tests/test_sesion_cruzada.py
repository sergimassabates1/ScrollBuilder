"""La API no reconoce la sesión de una petición que el navegador marca como de otro sitio (SB-930)."""

from pathlib import Path

import httpx
import pytest
from navegador import CLAVE, USUARIO, servidor

from bandeja.store import Store


@pytest.mark.parametrize(
    ("sitio", "estado"), [("cross-site", 401), ("same-origin", 200), (None, 200)]
)
def test_una_navegacion_desde_un_marco_aislado_no_lleva_la_sesion(
    tmp_path: Path, sitio: str | None, estado: int
) -> None:
    """Si falla, en Safari una web privada navega su marco a la API con la sesión puesta: WebKit manda
    la cookie `SameSite=Strict` desde un marco aislado y Chromium no."""
    with servidor(tmp_path, Store(tmp_path / "t.db")) as url, httpx.Client(base_url=url) as c:
        c.post("login", json={"usuario": USUARIO, "password": CLAVE}).raise_for_status()
        cabeceras = {"sec-fetch-site": sitio} if sitio else {}
        assert c.get("api/yo", headers=cabeceras).status_code == estado
