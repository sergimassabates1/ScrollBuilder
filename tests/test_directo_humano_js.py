"""Textos del panel «Te esperan a ti», ejecutados con Node."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

JS = Path(__file__).parents[1] / "src/bandeja/web/directo-humano.js"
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


def test_textos() -> None:
    assert js("m.textoBloquea(1)") == "bloquea 1 tarea"
    assert js("m.textoBloquea(4)") == "bloquea 4 tareas"
    assert js("m.textoBloquea(0)") == "no frena nada"
    assert js("m.textoDias(0)") == "desde hoy"
    assert js("m.textoDias(1)") == "hace 1 día"
    assert js("m.textoDias(3)") == "hace 3 días"


def test_resumen_y_color_seguro() -> None:
    assert js("m.resumen([])") == "Nada te espera: la IA no está parada por ti."
    # El total lo manda el servidor (cada tarea una vez): no se suma por filas ni lleva aclaración.
    assert (
        js("m.resumen([{bloquea:2},{bloquea:2}], 3)")
        == "2 cosas te esperan · frenan 3 tareas de IA"
    )
    assert js("m.resumen([{bloquea:0}], 0)") == "1 cosa te espera · no frenan nada de la IA"
    assert "puede contar" not in js("m.resumen([{bloquea:2}], 2)")
    assert js("m.colorCss('red;background:url(x)')") == "#8f98a6"
    assert js("m.colorCss('#ef8a3c')") == "#ef8a3c"


def test_enlace_de_la_primera_pantalla() -> None:
    assert js("m.textoEnlace(5, 6)") == "5 te esperan a ti · frenan 6 tareas de IA ↓"
    assert js("m.textoEnlace(1, 1)") == "1 te espera a ti · frena 1 tarea de IA ↓"
    assert js("m.textoEnlace(2, 0)") == "2 te esperan a ti ↓"
    assert js("m.textoEnlace(0, 0)") == ""


def test_no_dice_nada_te_espera_si_el_feed_tiene_algo() -> None:
    assert js("m.resumen([], 0, 2)") == "2 cosas te esperan en el Feed"
    assert js("m.resumen([], 0, 1)") == "1 cosa te espera en el Feed"
    assert js("m.resumen([{bloquea:0}], 0, 3)") == "1 aquí y 3 más en el Feed"
