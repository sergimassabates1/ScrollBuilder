"""El icono de Scroll Builder lleva al Feed, también en otra pestaña.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import mazo_ext
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright


def test_el_icono_lleva_al_feed(tmp_path: Path) -> None:
    """Si falla, el icono de arriba a la izquierda no lleva al Feed o Ctrl+clic no lo abre aparte."""
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)
    registro = Registro([mazo_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("logo_feed_navegador.js", url, carpeta_capturas(tmp_path))

    assert res.pop("errores") == []
    assert res and all(res.values()), res
