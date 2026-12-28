"""La lógica del Mazo de cartas y de sus piezas, con `node --test` (tests/js/)."""

import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
FICHEROS = ["cartas.test.js", "cartas-ext.test.js", "pasos.test.js", "piezas.test.js"]


@pytest.mark.skipif(NODE is None, reason="sin node")
@pytest.mark.parametrize("fichero", FICHEROS)
def test_cartas_node_test(fichero: str) -> None:
    js = Path(__file__).parent / "js" / fichero
    r = subprocess.run(
        [str(NODE), "--test", str(js)], capture_output=True, text=True, check=False, timeout=120
    )
    assert r.returncode == 0, r.stdout + r.stderr
