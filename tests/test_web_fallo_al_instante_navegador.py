"""Un primer mensaje que falla antes de que la web escuche el directo, en un navegador real.

Con el `Runner` de verdad y sin `claude` en el equipo (la instalación limpia), el run acaba en
`failed` en centésimas: antes de que la web abra el directo.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path
from typing import Any

from navegador import carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.runner import Runner
from bandeja.store import Store

pytestmark = requiere_playwright


def test_el_error_sale_en_la_conversacion_nueva_sin_recargar(tmp_path: Path) -> None:
    """Si la web pierde el final de un run que falla al instante, se queda en «En cola…»."""
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)
    runner = Runner(store, cfg, tmp_path, claude_bin="/nonexistent/claude")
    with servidor(tmp_path, store, runner, cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "fallo_al_instante_navegador.js", url, carpeta_capturas(tmp_path), timeout=60
        )
    assert "no está instalado" in res["hilo"]
    assert "En cola" not in res["hilo"]
    assert res["errores"] == []
