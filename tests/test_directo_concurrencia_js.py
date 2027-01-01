"""Lo puro de «Tu equipo» (`directo-concurrencia.js`), ejecutado con Node: cuánto
se mueve y qué se manda."""

import pytest
from test_directo_runs_js import JS, NODE
from test_directo_runs_js import js as _js

FRANJA = JS.with_name("directo-concurrencia.js")
pytestmark = pytest.mark.skipif(NODE is None, reason="sin node")


def js(expr: str) -> object:
    return _js(f"(()=>{{const m=require({str(FRANJA)!r});return {expr};}})()")


def test_el_punto_va_de_uno_al_tope() -> None:
    assert js("[0,1,7.4,99].map(v=>m.mover(v,40))") == [1, 1, 7, 40]


def test_con_pocas_a_la_vez_la_linea_es_mas_corta() -> None:
    assert js("[1,3,8,18,40].map(x=>m.escalaDe(x,40))") == [10, 10, 20, 40, 40]
