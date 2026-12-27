"""La franja de tareas a la vez de «En directo» en un navegador real. Playwright para Node
(`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

from navegador import carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def test_un_repintado_a_mitad_del_clic_no_se_come_la_pulsacion(tmp_path: Path) -> None:
    with servidor(tmp_path, Store(tmp_path / "t.db")) as url:
        res = guion("directo_concurrencia_clic_navegador.js", url, carpeta_capturas(tmp_path))
    assert res["abierta"] is True
