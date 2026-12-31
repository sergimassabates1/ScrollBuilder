"""Qué cuenta como visto en el Feed (`novedades.js`), con un reloj de mentira. Necesita node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).parents[1] / "src" / "bandeja" / "web" / "novedades.js"
GUION = """
const N = require(process.argv[1]);
let t = 0, feed = [], visto = [], mira = true, falla = false; const envios = [];
const en = (...ks) => ks.map((k) => ({ key: k.replace("!", ""), enPantalla: () => k.endsWith("!") }));
const n = N.crear({ ahora: () => t, publicaciones: () => feed, visto: () => visto, mirando: () => mira,
  enviar: async (c) => { envios.push(c); if (falla) throw new Error("sin red"); } });
(async () => {
  const out = {};
  feed = en("a", "b"); out.antes = n.cuantas();
  n.abrir(); out.alAbrir = [n.cuantas(), envios.length];
  t += N.RECIEN_MS + 1; feed = en("c", "a", "b"); n.actividad(); out.fueraDePantalla = n.cuantas();
  feed = en("c!", "a", "b"); n.actividad(); out.alPasar = n.cuantas();
  t += N.PRESENTE_MS + 1; feed = en("d!", "c", "a", "b"); n.revisar(); out.sinNadie = n.cuantas();
  n.actividad(); out.alVolver = n.cuantas();
  feed = en("c", "a", "b"); n.revisar(); feed = en("d", "c", "a", "b"); n.revisar(); out.vuelve = n.cuantas();
  mira = false; feed = en("e!"); n.actividad(); out.otraVista = n.cuantas();
  mira = true; falla = true; n.actividad(); await new Promise((r) => setTimeout(r, 0)); out.fallo = n.cuantas();
  falla = false; n.actividad(); out.reintento = n.cuantas();
  console.log(JSON.stringify(out));
})();
"""


@pytest.mark.skipif(not shutil.which("node"), reason="sin node")
def test_que_cuenta_como_visto() -> None:
    r = subprocess.run(["node", "-e", GUION, str(JS)], capture_output=True, text=True, check=True)
    assert json.loads(r.stdout) == {
        "antes": 2,
        "alAbrir": [0, 1],
        "fueraDePantalla": 1,  # llegó arriba mientras leía más abajo: aún no la ha visto
        "alPasar": 0,
        "sinNadie": 1,  # un Feed abierto sin nadie delante no calla los avisos del móvil
        "alVolver": 0,
        "vuelve": 1,
        "otraVista": 1,
        "fallo": 1,
        "reintento": 0,
    }
