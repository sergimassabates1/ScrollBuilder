"""Dónde salen los plugins instalados, con `node --test` (tests/js/plugins.test.js) y los espacios."""

import shutil
import subprocess
from pathlib import Path

import pytest

JS = [Path(__file__).parent / "js" / f"{n}.test.js" for n in ("plugins", "espacios", "mi_negocio")]
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_plugins_node_test() -> None:
    r = subprocess.run(
        [str(NODE), "--test", *map(str, JS)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert r.returncode == 0, r.stdout + r.stderr
