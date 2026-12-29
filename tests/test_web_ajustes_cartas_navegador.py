"""Los ajustes de las cartas en un navegador: sin «Redactar mejor las cartas» (va siempre) y el de
vencimientos con botones de 44 px. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


def test_en_ajustes_solo_queda_el_de_vencimientos(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion("ajustes_cartas_navegador.js", url, carpeta_capturas(tmp_path))
    for caso in res:
        assert caso["orden"] == ["vencimientos"]
        assert caso["alto"] >= 44
        assert caso["tresDias"]
