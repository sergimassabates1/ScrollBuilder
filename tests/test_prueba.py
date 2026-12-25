"""`scrollbuilder try`, `install.sh --try` y el lanzador del `.deb`.

En contenedores limpios se prueban a mano con `tests/contenedor/probar_try.py` y `probar_deb.py`.
"""

import http.cookiejar
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

import pytest

from bandeja import permisos, prueba
from bandeja.config import Config

RAIZ = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="no hay Windows nativo")


def _falso(carpeta: Path, nombre: str, cuerpo: str) -> None:
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / nombre).write_text(f"#!/bin/sh\n{cuerpo}\n", encoding="utf-8")
    (carpeta / nombre).chmod(0o755)


def _estado(abrir: urllib.request.OpenerDirector, url: str, **kw: object) -> tuple[int, dict]:
    cuerpo = kw.pop("json", None)
    cabeceras = {"content-type": "application/json", **kw}
    req = urllib.request.Request(
        url, data=None if cuerpo is None else json.dumps(cuerpo).encode(), headers=cabeceras
    )
    try:
        with abrir.open(req, timeout=10) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def _desde_127_0_0_2(puerto: int) -> int:
    """`GET /entrar` saliendo de 127.0.0.2 con el puerto de una conexión viva desde 127.0.0.1."""
    victima = socket.create_connection(("127.0.0.1", puerto), timeout=10)
    with victima, socket.socket() as imita:
        imita.settimeout(10)
        imita.bind(("127.0.0.2", victima.getsockname()[1]))
        imita.connect(("127.0.0.1", puerto))
        pide = f"GET /entrar HTTP/1.1\r\nHost: 127.0.0.1:{puerto}\r\nConnection: close\r\n\r\n"
        imita.sendall(pide.encode())
        return int(imita.recv(4096).split()[1])


def _codigo_http(abrir: urllib.request.OpenerDirector, url: str, **cabeceras: str) -> int:
    try:
        with abrir.open(urllib.request.Request(url, headers=cabeceras), timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def _esperar(listo: Callable[[], bool]) -> None:
    limite = time.monotonic() + 20
    while not listo():
        assert time.monotonic() < limite
        time.sleep(0.1)


def test_la_prueba_entra_con_un_enlace_y_al_cerrar_no_queda_nada(tmp_path: Path) -> None:
    """Si el enlace no entra (o entra dos veces), la cookie pisa la de la instalación real, la
    prueba deja activar el acceso de fuera o al cerrar quedan sus datos."""
    casa, temporal, bin_ = tmp_path / "casa", tmp_path / "tmp", tmp_path / "bin"
    _falso(bin_, "claude", "echo '{\"loggedIn\": true}'")
    real = casa / ".config" / "bandeja" / "config.toml"
    real.parent.mkdir(parents=True)
    real.write_text("port = 9999\n", encoding="utf-8")
    temporal.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BANDEJA_", "XDG_"))}
    env |= {
        "HOME": str(casa),
        "TMPDIR": str(temporal),
        "PATH": f"{bin_}:/usr/bin:/bin",
    }  # sin el codex del equipo
    # El navegador del equipo, falso: apunta con qué argumentos le llaman.
    navegador = tmp_path / "navegador"
    _falso(bin_, "apunta", f'echo "$@" >> "{navegador}"')
    env |= {"BROWSER": f"{bin_}/apunta %s", "DISPLAY": ":0"}
    p = subprocess.Popen(
        [sys.executable, "-m", "bandeja", "try"],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    tope = threading.Timer(90, p.kill)  # si el enlace nunca llega, que no se quede colgado
    tope.start()
    try:
        assert p.stdout
        salida = ""
        enlace = None
        for linea in p.stdout:
            salida += linea
            if enlace := re.search(r"(http://127\.0\.0\.1:\d+)/(entrar|movil#)", linea):
                break
        assert enlace and enlace[2] == "entrar", salida
        base = enlace[1]
        galletas = http.cookiejar.CookieJar()
        abrir = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(galletas)
        )
        _esperar(navegador.is_file)
        assert navegador.read_text(encoding="utf-8").split() == [f"{base}/entrar"]
        # Ni otra web ni quien imita desde 127.0.0.2 el puerto de una conexión de la víctima
        # entran, y ninguno de los dos gasta el enlace.
        assert _codigo_http(abrir, f"{base}/entrar", **{"sec-fetch-site": "cross-site"}) == 403
        if sys.platform == "linux":
            assert _desde_127_0_0_2(int(base.rpartition(":")[2])) == 403
        # `/entrar` redirige con el código solo a quien lanzó la prueba, y una vez.
        escrito = urllib.request.Request(f"{base}/entrar", headers={"sec-fetch-site": "none"})
        with abrir.open(escrito, timeout=10) as r:
            destino = r.url
        codigo = destino.partition("/movil#")[2]
        assert codigo, destino
        assert _codigo_http(abrir, f"{base}/entrar") == 410
        assert _estado(abrir, f"{base}/api/yo")[0] == 401
        estado, sesion = _estado(abrir, f"{base}/movil/canje", json={"codigo": codigo})
        assert estado == 200
        assert [c.name for c in galletas] == ["scrollbuilder_try"]
        assert _estado(abrir, f"{base}/api/yo")[0] == 200
        with abrir.open(f"{base}/", timeout=10) as r:
            assert "deleted when you close it" in r.read().decode()
        # Una demo sería un servicio que sigue vivo al cerrar la prueba.
        assert _codigo_http(abrir, f"{base}/api/demos") == 404
        sin_cookie = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        assert _estado(sin_cookie, f"{base}/movil/canje", json={"codigo": codigo})[0] == 401
        estado, error = _estado(
            abrir, f"{base}/api/acceso", json={"modo": "temporal"}, **{"x-csrf": sesion["csrf"]}
        )
        assert (estado, error.get("codigo")) == (400, "prueba"), error
        [carpeta] = temporal.glob("scrollbuilder-try-*")
        _solo_lectura = carpeta / "cache" / "go"
        _solo_lectura.mkdir(parents=True)
        (_solo_lectura / "modulo").write_text("x", encoding="utf-8")
        _solo_lectura.chmod(0o500)  # como la caché de módulos de Go
        p.send_signal(signal.SIGTERM)
        resto = p.stdout.read()
        assert p.wait(timeout=20) == 0, salida + resto
    finally:
        tope.cancel()
        if p.poll() is None:
            p.kill()
    assert "To install it" in resto
    assert not list(temporal.glob("scrollbuilder-*"))
    assert [f for f in casa.rglob("*") if f.is_file()] == [real]
    assert real.read_text(encoding="utf-8") == "port = 9999\n"


@pytest.mark.parametrize("con_uv", [True, False])
def test_install_try_no_instala_nada(tmp_path: Path, con_uv: bool) -> None:
    """Si `--try` instala el programa, pide instalar uv o deja en disco la copia temporal."""
    casa, temporal, bin_ = tmp_path / "casa", tmp_path / "tmp", tmp_path / "bin"
    casa.mkdir()
    temporal.mkdir()
    bin_.mkdir()
    for nombre in ("sh", "cat", "uname", "sed", "grep", "sort", "tail", "rm", "mkdir", "mktemp",
                   "env", "chmod", "dirname", "id", "tr", "head"):  # fmt: skip
        ruta = shutil.which(nombre)
        assert ruta
        (bin_ / nombre).symlink_to(ruta)
    _falso(bin_, "git", "printf 'x\\trefs/tags/v0.8.0\\n'")
    uvx = 'echo "uvx $*" >> "$HOME/llamadas"'
    if con_uv:
        _falso(bin_, "uv", 'echo "uv $*" >> "$HOME/llamadas"')
        _falso(bin_, "uvx", uvx)
    else:  # el instalador de Astral, falso: deja un uvx donde le digan
        instalador = tmp_path / "uv.sh"
        instalador.write_text(
            'mkdir -p "$UV_UNMANAGED_INSTALL"\n'
            f"printf '#!/bin/sh\\n%s\\n' '{uvx}' > \"$UV_UNMANAGED_INSTALL/uvx\"\n"
            'chmod +x "$UV_UNMANAGED_INSTALL/uvx"\n',
            encoding="utf-8",
        )
        _falso(bin_, "curl", f'cat "{instalador}"')
    r = subprocess.run(
        ["sh", "-s", "--", "--try", "--no-interactive", "--voice"],
        input=(RAIZ / "install.sh").read_text(encoding="utf-8"),
        env={"HOME": str(casa), "PATH": str(bin_), "TMPDIR": str(temporal)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    llamadas = (casa / "llamadas").read_text(encoding="utf-8").splitlines()
    assert "--voice does nothing with --try" in r.stdout
    assert len(llamadas) == 1 and llamadas[0].startswith("uvx ")
    assert llamadas[0].endswith("scrollbuilder@v0.8.0 scrollbuilder try")
    assert not list(temporal.iterdir())


@pytest.mark.parametrize(
    ("instalada", "esperado"),
    [(True, "abrir http://127.0.0.1:8123\n"), (False, "terminal -e LANZADOR --setup\n")],
)
def test_el_lanzador_instala_solo_la_primera_vez(
    tmp_path: Path, instalada: bool, esperado: str
) -> None:
    """Si el icono del menú reinstala a quien ya la tiene, o no hace nada a quien no."""
    casa, bin_ = tmp_path / "casa", tmp_path / "bin"
    apunte = tmp_path / "apunte"
    _falso(bin_, "curl", "exit 0")  # la web responde
    _falso(bin_, "xdg-open", f'echo "abrir $1" >> "{apunte}"')
    _falso(bin_, "xdg-terminal-exec", f'echo "terminal -e $*" >> "{apunte}"')
    if instalada:
        config = casa / ".config" / "bandeja"
        config.mkdir(parents=True)
        (config / "config.toml").write_text("port = 8123\n", encoding="utf-8")
        (config / "auth.json").write_text("{}", encoding="utf-8")
        _falso(casa / ".local" / "bin", "bandeja", "exit 1")
    lanzador = RAIZ / "deb" / "launch"
    r = subprocess.run(
        [str(lanzador)],
        env={"HOME": str(casa), "PATH": f"{bin_}:/usr/bin:/bin"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert apunte.read_text(encoding="utf-8") == esperado.replace("LANZADOR", str(lanzador))


def test_el_lanzador_no_arranca_un_segundo_servidor(tmp_path: Path) -> None:
    """Si el servicio tarda en responder y el icono levanta otro servidor en el mismo puerto."""
    casa, bin_ = tmp_path / "casa", tmp_path / "bin"
    apunte = tmp_path / "apunte"
    _falso(bin_, "curl", "exit 1")  # la web no llega a responder
    _falso(bin_, "sleep", "exit 0")
    _falso(bin_, "systemctl", "exit 0")  # el servicio existe y arranca
    _falso(bin_, "notify-send", f'echo "aviso $2" >> "{apunte}"')
    config = casa / ".config" / "bandeja"
    config.mkdir(parents=True)
    (config / "auth.json").write_text("{}", encoding="utf-8")
    _falso(casa / ".local" / "bin", "bandeja", f'echo "servir $*" >> "{apunte}"')
    r = subprocess.run(
        [str(RAIZ / "deb" / "launch")],
        env={"HOME": str(casa), "PATH": f"{bin_}:/usr/bin:/bin"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    lineas = apunte.read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 1 and lineas[0].startswith("aviso "), lineas


_TCP = """  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout
   0: 0100007F:C350 0100007F:1F90 01 00000000:00000000 00:00000000 00000000  {uid}  0 1
   1: 0100007F:1F90 0100007F:C350 01 00000000:00000000 00:00000000 00000000  1000   0 2
"""


@pytest.mark.parametrize(("dueno", "entra"), [(1000, True), (1001, False)])
def test_entrar_mira_de_quien_es_la_conexion(tmp_path: Path, dueno: int, entra: bool) -> None:
    """Si otro usuario del equipo se conecta a `/entrar` y se lleva el código."""
    tabla = tmp_path / "tcp"
    tabla.write_text(_TCP.format(uid=dueno), encoding="ascii")

    def mira(host: str, cliente: int = 0xC350, *tablas: Path) -> bool:
        return prueba.mismo_usuario(host, cliente, 0x1F90, tablas=tablas or (tabla,), uid=1000)

    assert mira("127.0.0.1") is entra
    assert not mira("127.0.0.2")
    assert not mira("127.0.0.1", 0xC351)  # ninguna fila
    assert not mira("127.0.0.1", 0xC350, tabla, tabla)  # más de una


def test_la_prueba_no_deja_leer_los_secretos_de_la_instalacion_real(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si con `BANDEJA_BASE` las reglas `deny` solo cubren la carpeta temporal."""
    casa, base = tmp_path / "casa", tmp_path / "prueba"
    monkeypatch.setenv("HOME", str(casa))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("BANDEJA_BASE", str(base))
    deny = permisos.reglas_nucleo(Config(), base / "data" / "bandeja", None)["deny"]
    for config in (casa / ".config" / "bandeja", base / "config" / "bandeja"):
        assert f"Read(/{config}/auth.json)" in deny
        assert f"Read(/{config}/secretos/**)" in deny


def test_si_no_se_puede_borrar_lo_dice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Si dice «cerrada y borrada» con los datos todavía en el disco."""
    base = tmp_path / "scrollbuilder-try-x"
    base.mkdir()
    monkeypatch.setattr(shutil, "rmtree", lambda *a, **k: None)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    assert prueba._cerrar(base, 0) == 1
    salida = capsys.readouterr().out
    assert str(base) in salida
    assert "deleted" not in salida.lower().replace("could not be deleted", "")
