"""Con `--dist loadgroup`, un montaje de módulo no se repite en cada proceso (SB-928)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).parent

MODULO = """
import os
from pathlib import Path

import pytest

MARCAS = Path(os.environ["MARCAS"])


@pytest.fixture(scope="module", params=["a", "b"])
def montaje(request):
    (MARCAS / f"montaje-{request.param}-{os.getpid()}").touch()


@pytest.fixture(scope="module")
def otro(montaje):
    pass


@pytest.mark.parametrize("n", range(8))
def test_directo(montaje, n):
    pass


@pytest.mark.parametrize("n", range(4))
def test_encadenado(otro, n):
    pass


@pytest.mark.parametrize("n", range(4))
def test_suelto(n):
    pass
"""


def test_cada_montaje_de_modulo_corre_una_vez(tmp_path: Path) -> None:
    pytest.importorskip("xdist")
    marcas = tmp_path / "marcas"
    marcas.mkdir()
    (tmp_path / "test_montajes.py").write_text(MODULO)
    (tmp_path / "conftest.py").write_text(
        "from agrupar import agrupar\n\n\n"
        "def pytest_collection_modifyitems(config, items):\n    agrupar(config, items)\n"
    )
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-n", "4", "--dist", "loadgroup", "-q", str(tmp_path)],
        env={**os.environ, "PYTHONPATH": str(TESTS), "MARCAS": str(marcas)},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "28 passed" in r.stdout, r.stdout  # 16 directos, 8 encadenados y 4 sueltos
    # Los dos parámetros del montaje, una vez cada uno.
    assert len(list(marcas.glob("montaje-a-*"))) == 1
    assert len(list(marcas.glob("montaje-b-*"))) == 1
