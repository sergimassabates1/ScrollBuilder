"""`ci-local.sh` no da por buena una batería a la que le faltan las pruebas de navegador (SB-861)."""

import os
import subprocess
from pathlib import Path

import pytest

GUION = Path(__file__).resolve().parents[1] / "ci-local.sh"


def test_sin_playwright_no_empieza(tmp_path: Path) -> None:
    if not (GUION.parent / ".git").exists():
        pytest.skip("sin repositorio git")
    r = subprocess.run(
        ["bash", str(GUION)],
        env={
            **os.environ,
            "PLAYWRIGHT_NODE": str(tmp_path / "no-esta"),
            "CI_LOCAL_LOG_DIR": str(tmp_path / "registros"),
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 2
    assert "--sin-navegador" in r.stderr and not (tmp_path / "registros").exists()
