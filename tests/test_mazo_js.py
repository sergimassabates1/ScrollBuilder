"""La lógica del mazo de la bandeja, con `node --test` (tests/js/mazo.test.js)."""

import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).parent / "js" / "mazo.test.js"
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_mazo_node_test() -> None:
    r = subprocess.run(
        [str(NODE), "--test", str(JS)], capture_output=True, text=True, check=False, timeout=120
    )
    assert r.returncode == 0, r.stdout + r.stderr
