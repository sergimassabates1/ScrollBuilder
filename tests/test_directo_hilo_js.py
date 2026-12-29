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


def test_al_redondear_las_partes_siguen_sumando_el_techo() -> None:
    assert js("m.enteros([54,22.5,13.5],90)") == [54, 23, 13]
    # a medio mover no suman el techo: se quedan como están
    assert js("m.enteros([70,22.5,13.5],90)") == [70, 22.5, 13.5]


def test_la_linea_solo_dice_ultima_visita_si_la_hubo_y_entra_en_lo_guardado() -> None:
    anillos = str(HILO.with_name("anillos.js"))
    casos = (
        "[['','2026-01-02T00:00:00Z'],['2026-01-02T00:00:00.000Z','2026-01-02T00:00:00Z'],"
        "['2025-12-01T00:00:00Z','2025-12-26T00:00:00Z']]"
    )
    assert _js(f"{casos}.map(c=>require({anillos!r}).periodo(...c))") == ["dia", "visita", "tope"]


def test_con_la_mano_en_una_fila_las_demas_no_se_mueven() -> None:
    """Un límite nuevo cambia el orden del servidor: la fila no se va de debajo del dedo."""
    filas = "[{id:'blog'},{id:'nuevo'},{id:'tienda'}]"
    assert js(f"m.enSuSitio({filas},['tienda','blog']).map(p=>p.id)") == ["tienda", "blog", "nuevo"]
