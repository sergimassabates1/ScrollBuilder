"""Textos, frescura y mapa del panel «Trabajando ahora», ejecutados con Node."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

JS = Path(__file__).parents[1] / "src/bandeja/web/directo-runs.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="sin node")


def js(expr: str, **vars: Any) -> Any:
    pre = "".join(f"const {k}={json.dumps(v)};" for k, v in vars.items())
    codigo = (
        f"const m=require({json.dumps(str(JS))});{pre}process.stdout.write(JSON.stringify({expr}));"
    )
    r = subprocess.run(
        [str(NODE), "-e", codigo], capture_output=True, text=True, check=True, timeout=30
    )
    return json.loads(r.stdout)


def test_hace() -> None:
    assert js("[0,1,2.4,59,60,125,3000,null].map(m.hace)") == [
        "ahora mismo",
        "hace 1 min",
        "hace 2 min",
        "hace 59 min",
        "hace 1 h",
        "hace 2 h",
        "hace 2 d",
        "sin dato",
    ]


def test_frescura() -> None:
    assert js("[0,14,15,59,60,500,null].map(m.frescura)") == [
        "reciente",
        "reciente",
        "quieto",
        "quieto",
        "parado",
        "parado",
        "parado",
    ]


def test_titular_en_singular_y_plural() -> None:
    esperado = ["0 tareas en marcha", "1 tarea en marcha", "3 tareas en marcha"]
    assert js("[0,1,3].map(m.titular)") == esperado


def test_lanzador_parado_explica_por_que_cero_no_es_un_fallo() -> None:
    lz = {"motivo": "Lanzador parado por el techo de uso (95 %): 28 tareas listas esperan."}
    assert (
        js("m.textoLanzador(lz,0)", lz=lz)
        == "Nada en marcha. Lanzador parado por el techo de uso (95 %): "
        "28 tareas listas esperan."
    )
    assert (
        js("m.textoLanzador(lz,3)", lz=lz)
        == "Lanzador parado por el techo de uso (95 %): 28 tareas listas esperan."
    )
    assert js("m.textoLanzador({motivo:null},3)") == ""  # corre lo que toca: nada que explicar
    assert js("m.textoLanzador({motivo:null},0)") == "Ahora mismo no hay nada en marcha."
    assert js("m.textoLanzador(null,0)") == "Ahora mismo no hay nada en marcha."


def test_subagente() -> None:
    assert js("m.textoSub({tipo:'ayudante',descripcion:'lee 40 ficheros'})") == (
        "ayudante · lee 40 ficheros"
    )
    assert js("m.textoSub({tipo:'cto',actividad:'corre tests'})") == "cto · corre tests"
    assert js("m.textoSub({tipo:'subagente',descripcion:''})") == "subagente · sin detalle"


def test_mapa_por_tarea_y_firma_estable() -> None:
    v = {
        "runs": [
            {"run": "b", "task": "WEB-2", "minutos": 4, "ultima": "2026-12-01T10:00:00Z"},
            {"run": "a", "task": None, "minutos": 9},
        ],
        "sinProceso": [{"id": "WEB-1"}],
    }
    assert js("m.mapa(v)", v=v) == {"WEB-2": {"minutos": 4, "ultima": "2026-12-01T10:00:00Z"}}
    assert js("m.mapa(null)") is None  # sin dato: la bandeja se comporta como antes
    # Los minutos no cambian la firma (si no, repintaría cada minuto); quién corre, sí.
    v2 = json.loads(json.dumps(v))
    v2["runs"][0]["minutos"] = 99
    assert js("m.firma(a)==m.firma(b)", a=v, b=v2) is True
    v2["runs"].pop()
    assert js("m.firma(a)==m.firma(b)", a=v, b=v2) is False


def test_color_seguro() -> None:
    assert js("m.colorCss('red;background:url(x)')") == "#8f98a6"
    assert js("m.colorCss('#ef8a3c')") == "#ef8a3c"
