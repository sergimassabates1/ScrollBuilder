"""La geometría del círculo, con Node: lo que un navegador no deja ver celda a celda."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "src" / "bandeja" / "circulo_web" / "circulo.js"


@pytest.mark.skipif(not shutil.which("node"), reason="sin Node")
def test_cada_tarea_tiene_su_celda_y_con_pocas_el_backlog_no_queda_lejos() -> None:
    """Si el reparto pierde tareas, el círculo miente; si el backlog se dibuja en el borde con casi
    nada dentro, en el móvil el círculo sale diminuto."""
    guion = f"""
const api = require({json.dumps(str(JS))});
const tareas = [];
for (let i = 0; i < 12; i++) tareas.push({{ i: "T-" + i, s: i % 3 ? "a" : "b", w: "yo", e: "ranb"[i % 4] }});
const d = api.disposicion(tareas, [], (w) => ({{ name: "Tú", sigla: "Tú" }}), "");
const celdas = d.sectores.flatMap((s) => s.personas.flatMap((p) => p.celdas));
process.stdout.write(JSON.stringify({{ total: d.total, celdas: celdas.length, radio: d.radio }}));
"""
    r = subprocess.run(["node", "-e", guion], capture_output=True, text=True, check=True)
    out = json.loads(r.stdout)
    assert (out["total"], out["celdas"]) == (12, 12)
    assert out["radio"] < 300  # sin arrimar el backlog, más de 280 + margen


@pytest.mark.skipif(not shutil.which("node"), reason="sin Node")
def test_dos_proyectos_no_se_rotulan_igual() -> None:
    """Si «Proyecto 1» y «Proyecto 2» salen como «PROYECTO», no se sabe cuál es cada gajo."""
    guion = f"""
const api = require({json.dumps(str(JS))});
process.stdout.write(JSON.stringify([...api.rotulos(["Proyecto 1", "Proyecto 2", "Tienda"]).values()]));
"""
    r = subprocess.run(["node", "-e", guion], capture_output=True, text=True, check=True)
    assert json.loads(r.stdout) == ["PROY. 1", "PROY. 2", "TIENDA"]
