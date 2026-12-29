"""El servidor de la demo arranca de una carpeta vacía y responde (SB-618)."""

import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SERVIDOR = Path(__file__).resolve().parents[1] / "docs" / "demo" / "servidor.py"


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_el_servidor_de_la_demo_arranca_y_responde_200(tmp_path: Path) -> None:
    puerto = _puerto_libre()
    log = tmp_path / "servidor.log"
    with log.open("wb") as salida:
        proceso = subprocess.Popen(
            [sys.executable, str(SERVIDOR), str(tmp_path / "casa"), str(puerto)],
            stdout=salida,
            stderr=subprocess.STDOUT,
            env=os.environ.copy(),
        )
    try:
        estado = None
        limite = time.monotonic() + 60
        while estado is None and proceso.poll() is None and time.monotonic() < limite:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/", timeout=5) as r:
                    estado = r.status
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                time.sleep(0.2)
        assert estado == 200, log.read_text(encoding="utf-8", errors="replace")
    finally:
        proceso.terminate()
        try:
            proceso.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proceso.kill()
            proceso.wait()
