"""Los carriles de subagentes (`web/carriles.js`): qué tramo y qué orden, con Node."""

import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
JS = Path(__file__).parent / "js" / "carriles.test.js"


@pytest.mark.skipif(NODE is None, reason="sin Node")
def test_carriles_js() -> None:
    r = subprocess.run(
        [str(NODE), "--test", str(JS)], capture_output=True, text=True, check=False, timeout=120
    )
    assert r.returncode == 0, r.stdout + r.stderr
