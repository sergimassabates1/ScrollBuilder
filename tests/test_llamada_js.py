"""La lógica de la web de la llamada en directo, con `node --test` (tests/js/llamada-live*)."""

import shutil
import subprocess
from pathlib import Path

import pytest

JS = sorted((Path(__file__).parent / "js").glob("llamada-live*.test.js"))
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_llamada_node_test() -> None:
    assert JS, "no se ha encontrado ningún tests/js/llamada-live*.test.js"
    r = subprocess.run(
        [str(NODE), "--test", *map(str, JS)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert r.returncode == 0, r.stdout + r.stderr
