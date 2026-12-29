"""Lo puro de «Tu equipo» (`directo-concurrencia.js`), ejecutado con Node: qué punto se coge, cuánto
se mueve y qué se manda."""

import pytest
from test_directo_runs_js import JS, NODE
from test_directo_runs_js import js as _js

FRANJA = JS.with_name("directo-concurrencia.js")
pytestmark = pytest.mark.skipif(NODE is None, reason="sin node")


def js(expr: str) -> object:
    return _js(f"(()=>{{const m=require({str(FRANJA)!r});return {expr};}})()")


def test_minimo_y_maximo_no_se_cruzan_y_la_media_los_acompana() -> None:
    a = "{min:4,media:8,max:18}"
    assert js(f"m.mover('min',30,{a},40)") == {"min": 18, "media": 18, "max": 18}
    # Subir el mínimo no baja la media, que es la que evita el freno del reparto
    assert js(f"m.mover('min',5,{a},40)") == {"min": 5, "media": 8, "max": 18}
    assert js(f"m.mover('min',0,{a},40)") == {"min": 0, "media": 0, "max": 18}
    assert js(f"m.mover('max',6,{a},40)") == {"min": 4, "media": 6, "max": 6}
    assert js("m.mover('max',0,{min:0,media:0,max:3},40)") == {"min": 0, "media": 0, "max": 1}


def test_se_coge_el_punto_mas_cercano_aunque_el_otro_este_encima() -> None:
    assert js("[m.asaEn(101,100,107),m.asaEn(106,100,107),m.asaEn(100,100,100)]") == [
        "min",
        "max",
        None,
    ]


def test_con_pocas_a_la_vez_la_linea_es_mas_corta() -> None:
    assert js("[1,3,8,18,40].map(x=>m.escalaDe(x,40))") == [10, 10, 20, 40, 40]


def test_solo_se_manda_lo_movido() -> None:
    t = "{min:2,media:3,max:9,movidas:{%s}}"
    assert js(f"m.cuerpoTareas({t % 'max:true'})") == {"max": 9}
    assert js(f"m.cuerpoTareas({t % 'min:true,media:true'})") == {"min": 2, "media": 3}
