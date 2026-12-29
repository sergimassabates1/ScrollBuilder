"""El clic de un aviso en el service worker (`sw.js`), con un navegador de mentira. Necesita node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).parents[1] / "src" / "bandeja" / "web" / "sw.js"
GUION = """
const oyentes = {}, mensajes = []; let icono = null;
let puestos = [["feed", ""], ["pregunta", "t:1"], ["otra", null]].map(([tag, mazo]) => ({
  tag, data: { mazo }, close() { puestos = puestos.filter((x) => x !== this); } }));
globalThis.self = {
  addEventListener: (n, f) => { oyentes[n] = f; },
  registration: { getNotifications: async () => [...puestos], showNotification: async () => {} },
  navigator: { setAppBadge: async (n) => { icono = n; }, clearAppBadge: async () => { icono = 0; } },
  clients: { matchAll: async () => [{ focus: async () => {}, postMessage: (m) => mensajes.push(m) }] },
};
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
(async () => {
  const lanzar = async (n, ev) => { const e = []; oyentes[n]({ ...ev, waitUntil: (p) => e.push(p) }); await Promise.all(e); };
  await lanzar("push", { data: { json: () => ({ title: "x", tag: "feed", mazo: "", n: 3 }) } });
  const antes = icono;
  await lanzar("notificationclick", { notification: puestos[1] });
  console.log(JSON.stringify({ antes, icono, quedan: puestos.map((x) => x.tag), abre: mensajes[0].mazo }));
})();
"""


@pytest.mark.skipif(not shutil.which("node"), reason="sin node")
def test_tocar_un_aviso_del_feed_quita_todos_los_del_feed_y_el_numero() -> None:
    r = subprocess.run(["node", "-e", GUION, str(JS)], capture_output=True, text=True, check=True)
    assert json.loads(r.stdout) == {"antes": 3, "icono": 0, "quedan": ["otra"], "abre": "t:1"}
