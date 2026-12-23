"""Conectar un móvil con el QR, de punta a punta en un navegador.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor
from test_acceso import SistemaFalso

from bandeja.acceso import Acceso
from bandeja.store import Store

pytestmark = requiere_playwright


def test_conectar_un_movil(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    acceso = Acceso(tmp_path, 8790, SistemaFalso(), espera=lambda s: None, reintentos=1)
    acceso.tailscale()
    acceso.esperar()
    with servidor(tmp_path, store, RunnerFalso(store), acceso=acceso) as url:
        res: dict[str, Any] = guion(
            "movil_navegador.js", url, carpeta_capturas(tmp_path), timeout=90
        )
    assert res["anchoQr"] > 100
    assert "Caduca en 9:5" in res["bloque"] or "Caduca en 10:00" in res["bloque"]
    assert res["urlTelefono"].endswith("/") and "#" not in res["urlTelefono"]
    assert "Se ha conectado un móvil" in res["aviso"]
    assert "Móvil conectado" in res["trasCanje"]
    assert "ya no vale" in res["usado"] and "#" not in res["urlUsado"]
    assert res["errores"] == []
