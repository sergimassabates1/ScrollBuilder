"""`ci-local.sh` no da por buena una batería a la que le faltan las pruebas de navegador (SB-861)."""

import fcntl
import os
import signal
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


def test_con_otra_bateria_en_marcha_espera_su_turno(tmp_path: Path) -> None:
    """Varias a la vez dejaban el equipo sin respirar: solo corre una."""
    if not (GUION.parent / ".git").exists():
        pytest.skip("sin repositorio git")
    turno = tmp_path / "bandeja-ci" / "turno"
    turno.parent.mkdir()
    with turno.open("w") as ocupado:
        fcntl.flock(ocupado, fcntl.LOCK_EX)
        proc = subprocess.Popen(
            ["timeout", "20", "bash", str(GUION), "--sin-navegador"],
            env={**os.environ, "XDG_STATE_HOME": str(tmp_path)},
            stdout=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        try:
            assert proc.stdout is not None
            primeras = proc.stdout.readline() + proc.stdout.readline()
            assert "espero mi turno" in primeras
        finally:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
