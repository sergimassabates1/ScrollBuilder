"""Con el ordenador apagado o dormido, la app dice lo que pasa y vuelve sola.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

from navegador import (
    RunnerFalso,
    carpeta_capturas,
    guion,
    requiere_playwright,
    servidor,
    sin_webkit,
)

from bandeja.store import Store

pytestmark = requiere_playwright


@sin_webkit("no se ha probado el service worker en el WebKit del simulador")
def test_sin_el_ordenador_sale_la_pantalla_y_vuelve_sola(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res = guion("pc_apagado_navegador.js", url, carpeta_capturas(tmp_path))

    assert res == {
        "errores": [],
        "apagado": True,
        "sinBarra": True,
        "guardado": 0,
        "privada": 0,
        "vuelve": True,
        "tunel": True,
        "boton": True,
    }
