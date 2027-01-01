"""«En directo» se repinta entero: el control de «Tu equipo» que tenía el foco lo recupera."""

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import recursos
from bandeja.store import Store

pytestmark = requiere_playwright


def test_repintar_no_saca_el_teclado_de_tu_equipo(tmp_path, monkeypatch) -> None:
    equipo = recursos.Lectura(33, 8, 0.5, 16, mem_total_gb=64)
    monkeypatch.setattr(recursos, "leer", lambda: equipo)
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res = guion("directo_foco_navegador.js", url, carpeta_capturas(tmp_path))
    assert res["errores"] == []
    quieto = {"foco": "techo", "movido": 0}
    assert res["tras"] == quieto and res["aMedias"] == quieto and res["arriba"] == quieto
    # La tecla de después de repintar cuenta, y lo movido sin guardar no se pierde
    assert (res["tecla"], res["dos"]) == (99, 98)
    assert res["fuera"]["foco"] == "BODY" and res["cabecera"] != "techo"
