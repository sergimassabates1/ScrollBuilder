"""Las cuentas del visor de adjuntos, con `node --test` (tests/js/visor.test.js)."""

import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_visor_node_test() -> None:
    js = Path(__file__).parent / "js" / "visor.test.js"
    r = subprocess.run(
        [str(NODE), "--test", str(js)], capture_output=True, text=True, check=False, timeout=120
    )
    assert r.returncode == 0, r.stdout + r.stderr
