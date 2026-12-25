"""Qué modelos marca el selector como caros, con `node --test` (tests/js/coste.test.js)."""

import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_coste_node_test() -> None:
    js = Path(__file__).parent / "js" / "coste.test.js"
    r = subprocess.run(
        [str(NODE), "--test", str(js)], capture_output=True, text=True, check=False, timeout=120
    )
    assert r.returncode == 0, r.stdout + r.stderr
