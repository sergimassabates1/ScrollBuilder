"""El almacén de IndexedDB de la cola de envíos, con un IndexedDB de mentira en node. Sin node, se saltan."""

import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).parents[1] / "src" / "bandeja" / "web" / "cola-envio.js"
NODE = shutil.which("node")

# Como un Safari que no guarda Blobs en una sesión privada: la petición falla, el aviso sube a la transacción con su
# `error` todavía sin poner y después la aborta.
GUION = r"""
const C = require(process.argv[1]);
const sueltas = [];
process.on("unhandledRejection", (motivo) => sueltas.push(String(motivo)));
const db = {
  transaction: () => {
    const t = { error: null };
    t.objectStore = () => ({ put: () => {
      const r = { error: new Error("sin Blobs") };
      setTimeout(() => { r.onerror(); t.onerror(); t.onabort(); });
      return r;
    } });
    return t;
  },
};
const idb = { open: () => { const q = { result: db }; setTimeout(() => q.onsuccess()); return q; } };
(async () => {
  const motivo = await C.almacenIDB(idb).ponerTrozo("a", 0, "x").then(() => "guardado", (e) => e.message);
  await new Promise((ok) => setTimeout(ok, 20));
  console.log(JSON.stringify({ motivo, sueltas }));
})();
"""


@pytest.mark.skipif(not NODE, reason="sin node")
def test_un_guardado_que_falla_no_deja_una_promesa_sin_recoger() -> None:
    """Si falla, cada audio que el móvil no puede guardar sale como error de la web («null»)."""
    r = subprocess.run(["node", "-e", GUION, str(JS)], capture_output=True, text=True, check=True)
    assert r.stdout.strip() == '{"motivo":"sin Blobs","sueltas":[]}'
