"""La cuenta puesta desde el instalador: vincular sin servidor en marcha y, después, la contraseña."""

import json
import os
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient
from test_acceso import PASS, _login
from test_cuentas import SERVICIO, ServicioFalso, _app

from bandeja import cli, instalar, vincular
from bandeja.auth import Auth
from bandeja.cuentas import Cuentas, ErrorCuenta


@pytest.fixture
def servicio() -> ServicioFalso:
    return ServicioFalso()


def _puerto() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _pedir(url: str, cuerpo: dict[str, Any] | None = None, host: str = "") -> tuple[int, str]:
    cabeceras = {"content-type": "application/json"} | ({"host": host} if host else {})
    datos = None if cuerpo is None else json.dumps(cuerpo).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, datos, cabeceras), timeout=5) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_vincula_sin_servidor_y_la_cuenta_queda_como_unica_entrada(
    tmp_path: Path, servicio: ServicioFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    cuentas = Cuentas(tmp_path, SERVICIO, pedir=servicio)
    puerto = _puerto()
    salida: list[str] = []
    abierto = threading.Event()

    def apuntar(*a: Any, **k: Any) -> None:
        salida.append(str(a[0]))
        abierto.set()

    monkeypatch.setattr("builtins.print", apuntar)
    hecho: list[bool] = []
    hilo = threading.Thread(
        target=lambda: hecho.append(vincular.vincular(cuentas, puerto, "PC", espera=20))
    )
    hilo.start()
    assert abierto.wait(5)
    assert salida[0].startswith(f"@url {SERVICIO}/entrar?flujo=")
    estado = servicio.flujos[0]["estado"]
    base = f"http://127.0.0.1:{puerto}"
    assert servicio.flujos[0]["origen"] == base
    # Ni un `estado` inventado, ni otro Host (DNS rebinding), vinculan nada.
    assert _pedir(f"{base}/cuenta/canje", {"codigo": "c", "estado": "otro"})[0] == 400
    malo = {"codigo": "c", "estado": estado}
    assert _pedir(f"{base}/cuenta/canje", malo, host="malo.ejemplo.com")[0] == 404
    assert not cuentas.vinculada
    assert _pedir(f"{base}/cuenta/vuelta")[0] == 200
    assert _pedir(f"{base}/cuenta/canje", {"codigo": "c", "estado": estado})[0] == 200
    hilo.join(10)
    assert hecho == [True]
    assert cuentas.estado()["sinPassword"] and cuentas.pendiente_abrir()
    with pytest.raises(ErrorCuenta):
        cuentas.desvincular()
    with pytest.raises(ErrorCuenta):
        cuentas.ajustar(True)


def test_sin_respuesta_no_vincula(tmp_path: Path, servicio: ServicioFalso) -> None:
    cuentas = Cuentas(tmp_path, SERVICIO, pedir=servicio)
    assert vincular.vincular(cuentas, _puerto(), "PC", espera=0.1) is False
    assert not cuentas.vinculada


# Otro proceso, con su entrada de verdad: `vincular` la lee por el descriptor 0.
CON_ENTRADA = """import sys
from pathlib import Path
from test_cuentas import SERVICIO, ServicioFalso
from bandeja import vincular
from bandeja.cuentas import Cuentas
cuentas = Cuentas(Path(sys.argv[1]), SERVICIO, pedir=ServicioFalso())
sys.exit(0 if vincular.vincular(cuentas, int(sys.argv[2]), "PC", cancelable=True) else 1)
"""


@pytest.mark.parametrize("escrito", [b"cancel\n", b""], ids=["cancelar", "ventana-cerrada"])
def test_cancelar_o_cerrar_la_entrada_suelta_el_puerto(tmp_path: Path, escrito: bytes) -> None:
    puerto = _puerto()
    r = subprocess.run(  # `input` se escribe y se cierra; sin cancelar esperaría 10 minutos
        [sys.executable, "-c", CON_ENTRADA, str(tmp_path), str(puerto)],
        input=escrito,
        env=os.environ | {"PYTHONPATH": str(Path(__file__).parent)},
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 1, r.stdout + r.stderr
    assert b"@url " in r.stdout
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", puerto))


def test_sin_config_vincula_en_el_puerto_que_usara_init(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    usados: list[int] = []
    monkeypatch.setattr(instalar, "puerto_para_instalar", lambda ruta: (8793, False))
    monkeypatch.setattr(vincular, "vincular", lambda _c, puerto, *a, **k: usados.append(puerto))
    cli.main(["--config", str(tmp_path / "no-existe.toml"), "vincular"])
    assert usados == [8793]


def test_quien_entro_con_su_cuenta_pone_su_primera_contrasena(
    tmp_path: Path, servicio: ServicioFalso
) -> None:
    cuentas = Cuentas(tmp_path / "cfg", SERVICIO, pedir=servicio)
    app = _app(tmp_path, servicio, cuentas=cuentas)
    with TestClient(app, base_url="https://testserver") as c:
        cab = _login(c)
        nueva = "otra-contraseña-larga"
        assert (
            c.post("/api/cuenta/password", json={"password": nueva}, headers=cab).status_code == 409
        )
        cuentas._guardar({"servicio": SERVICIO, "llave": "k", "sinPassword": True})
        assert (
            c.post("/api/cuenta/password", json={"password": "corta"}, headers=cab).status_code
            == 400
        )
        assert c.post("/api/cuenta/desvincular", headers=cab).status_code == 409
        r = c.post("/api/cuenta/password", json={"password": nueva}, headers=cab)
        assert r.status_code == 200 and not r.json()["sinPassword"]
        assert c.get("/api/cuenta").status_code == 200  # la sesión sigue
    guardado = Auth(tmp_path / "cfg" / "auth.json")
    assert guardado.check("ana", nueva, "1.1.1.1") and not guardado.check("ana", PASS, "1.1.1.1")
