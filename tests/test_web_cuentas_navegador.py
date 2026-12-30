"""Vincular la bandeja a una cuenta y entrar desde otro dispositivo, en un navegador real y con el
servicio de cuentas de verdad (en local). Sin Playwright o sin el servicio a mano, se salta."""

import re
import subprocess
import time
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.config import Config
from bandeja.store import Store

LOCAL = Path(__file__).resolve().parents[2] / "ops" / "cuentas-bandeja" / "test" / "local.js"
pytestmark = [
    requiere_playwright,
    pytest.mark.skipif(not LOCAL.is_file(), reason="el servicio de cuentas no está en esta copia"),
]


def test_vincular_y_entrar_desde_un_movil_nuevo(tmp_path: Path) -> None:
    registro = tmp_path / "servicio.log"
    with registro.open("w") as salida:
        proc = subprocess.Popen(["node", str(LOCAL), "0"], stdout=salida, stderr=salida)
    try:
        for _ in range(100):
            if m := re.search(r"http://127\.0\.0\.1:\d+", registro.read_text()):
                break
            time.sleep(0.05)
        assert m, registro.read_text()
        datos = config(tmp_path).model_dump(by_alias=True) | {"cuentas_url": m.group(0)}
        store = Store(tmp_path / "t.db")
        with servidor(tmp_path, store, RunnerFalso(store), cfg=Config.model_validate(datos)) as url:
            # `localhost` y `127.0.0.1` son webs distintas para el navegador, como en producción:
            # así las cookies `Strict` se prueban de verdad.
            r = guion(
                "cuentas_navegador.js",
                url.replace("127.0.0.1", "localhost"),
                carpeta_capturas(tmp_path),
                extra=[m.group(0), str(registro)],
            )
    finally:
        proc.terminate()
        proc.wait(5)
    assert r == {
        "botonAntes": False,
        "vueltaLimpia": True,
        "pideDeSerie": False,
        "movilDentro": True,
        "sinTeclear": True,
        "salidaCompleta": True,
        "pedidoBorrado": True,
        "otraFuera": True,
        "desborda": False,
        "errores": [],
    }
