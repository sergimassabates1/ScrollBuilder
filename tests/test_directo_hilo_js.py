"""Lo puro de «El hilo» (`directo-hilo.js`), ejecutado con Node: qué límite pone cada gesto."""

import pytest
from test_directo_runs_js import JS, NODE
from test_directo_runs_js import js as _js

HILO = JS.with_name("directo-hilo.js")
pytestmark = pytest.mark.skipif(NODE is None, reason="sin node")


def js(expr: str) -> object:
    return _js(f"(()=>{{const m=require({str(HILO)!r});return {expr};}})()")


def test_arrastrar_al_final_quita_el_limite_solo_si_se_puede() -> None:
    # línea de 200 px desde x=100, de 0 a 90 %
    assert js("[100,200,300,999,0].map(x=>m.limiteDeX(x,100,200,90,true))") == [
        0,
        45,
        None,
        None,
        0,
    ]
    assert js("m.limiteDeX(300,100,200,90,false)") == 90


def test_teclado_desde_sin_limite_baja_del_techo_y_vuelve() -> None:
    teclas = ["ArrowLeft", "PageDown", "Home", "End", "ArrowRight"]
    assert js(f"{teclas}.map(k=>m.limiteDeTecla(k,null,90,true))") == [89, 80, 0, None, None]
    assert js("m.limiteDeTecla('Tab',40,90,true)===undefined") is True


def test_pasado_del_techo_la_linea_llega_hasta_lo_usado() -> None:
    assert js("[m.escala({techo:90,u:62}),m.escala({techo:90,u:93.4})]") == [90, 94]


def test_dos_colores_iguales_ensenan_el_nombre() -> None:
    assert js("m.coloresRepetidos([{color:'#0AF000'},{color:'#0af000'}])") is True
    assert js("m.coloresRepetidos([{color:'#0AF000'},{color:'#0af001'}])") is False
