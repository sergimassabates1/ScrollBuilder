"""Textos y cuerpo de la confirmación de «Cancelar tarea», ejecutados con Node."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

JS = Path(__file__).parents[1] / "src/bandeja/web/cancelar.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="sin node")


def js(expr: str) -> Any:
    codigo = f"const m=require({json.dumps(str(JS))});process.stdout.write(JSON.stringify({expr}));"
    r = subprocess.run(
        [str(NODE), "-e", codigo], capture_output=True, text=True, check=True, timeout=30
    )
    return json.loads(r.stdout)


def test_pregunta_y_efecto() -> None:
    assert js("m.pregunta('T-9')") == "¿Cancelar T-9?"
    assert "Ninguna tarea la espera" in js("m.efecto(0)")
    assert js("m.efecto(1)").startswith("1 tarea espera a esta")
    assert js("m.efecto(3)").startswith("3 tareas esperan a esta")


def test_efecto_en_la_fila_solo_dice_lo_que_arrastra() -> None:
    assert js("m.efectoEnFila(0, false)") == ""
    assert js("m.efectoEnFila(0, true)") == "Se para lo que está haciendo."
    assert js("m.efectoEnFila(1, false)") == "1 tarea la espera y queda bloqueada."
    assert js("m.efectoEnFila(2, true)") == (
        "Se para lo que está haciendo. 2 tareas la esperan y quedan bloqueadas."
    )


def test_opciones_dejan_las_bloqueadas_por_defecto_y_dicen_que_pasa() -> None:
    ops = js("m.OPCIONES(2)")
    assert [o["v"] for o in ops] == ["mantener", "quitar", "cancelar"]
    assert "seguirán bloqueadas" in ops[0]["d"]
    assert "quedan sin este bloqueo" in ops[1]["d"]


def test_cuerpo_limpia_el_motivo_y_no_acepta_acciones_raras() -> None:
    c = js("m.cuerpo(7,'  ya  no\\n hace falta ','quitar')")
    assert c == {"if_version": 7, "dependientes": "quitar", "motivo": "ya no hace falta"}
    assert js("m.cuerpo(1,'','borrar-todo')") == {"if_version": 1, "dependientes": "mantener"}
    assert len(js("m.cuerpo(1,'x'.repeat(900),'mantener').motivo")) == 500


def test_texto_hecho_y_motivo() -> None:
    assert js("m.textoHecho('A-1',{dependientes:{accion:'quitar',ids:['B-2','B-3']}})") == (
        "A-1 cancelada · 2 tareas sin su bloqueo"
    )
    assert js("m.textoHecho('A-1',{dependientes:{accion:'cancelar',ids:['B-2']}})") == (
        "A-1 cancelada, y 1 tarea más"
    )
    assert js("m.textoHecho('A-1',{})") == "A-1 cancelada"
    c = "{by:'yo',at:'2026-12-02T11:00:00Z',motivo:'duplicada'}"
    assert js(f"m.textoMotivo({c}, 'Ana')") == "Cancelada por Ana el 2026-12-02: duplicada"
    assert js(f"m.textoMotivo({c})") == "Cancelada por ti el 2026-12-02: duplicada"
    assert js("m.textoMotivo({at:'2026-12-02T11:00:00Z'})").endswith("sin motivo escrito")
