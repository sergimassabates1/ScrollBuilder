"""Los errores de la web llegan al recuento sin su texto.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import json
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store
from bandeja.telemetria import Responsable, Telemetria

pytestmark = requiere_playwright


def test_un_error_de_la_web_se_cuenta_sin_su_texto(tmp_path: Path) -> None:
    """Si `errores.js` no engancha (o manda el mensaje), no nos enteramos o sale texto."""
    tel = Telemetria(
        tmp_path,
        responsable=Responsable("Ana", "a@ejemplo.com", "https://t.ejemplo.com", "Proveedor"),
    )
    tel.activar()
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), telemetria=tel) as url:
        res = guion("errores_web.js", url, carpeta_capturas(tmp_path), timeout=60)
    cuerpos = [json.loads(c) for c in res["cuerpos"]]
    assert sorted(c["tipo"] for c in cuerpos) == ["PromesaRechazada", "TypeError"]
    assert all(set(c) == {"donde", "tipo"} and c["donde"] == "web:bandeja" for c in cuerpos)
    [dia] = json.loads(tel.ruta.read_text())["errores"].values()
    assert dia == {"web:bandeja TypeError": 1, "web:bandeja PromesaRechazada": 1}
