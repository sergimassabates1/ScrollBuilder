"""«En este equipo»: contra un servidor falso que sigue la API de `sd-server`
(`examples/server/routes_openai.cpp` de stable-diffusion.cpp)."""

import base64
import contextlib
import ipaddress
import json
import shutil
import socket
import ssl
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest
from navegador import CLAVE, USUARIO, WEB
from starlette.testclient import TestClient

from bandeja import imagen, integraciones
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import cargar_config
from bandeja.extensiones import registro_de
from bandeja.imagen import local
from bandeja.imagen import proveedores as pv
from bandeja.imagen.catalogo import integraciones_imagen
from bandeja.instalar import crear_config
from bandeja.store import Store


class SdFalso(BaseHTTPRequestHandler):
    modelos: ClassVar[list[dict[str, str]]] = [{"id": "sd-cpp-local"}]
    pedidas: ClassVar[list[tuple[str, dict[str, str], bytes]]] = []

    def log_message(self, *a: Any) -> None:
        pass

    def _json(self, estado: int, cuerpo: Any) -> None:
        datos = json.dumps(cuerpo).encode()
        self.send_response(estado)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self) -> None:
        self._json(200, {"data": self.modelos})

    def do_POST(self) -> None:
        cuerpo = self.rfile.read(int(self.headers["Content-Length"]))
        self.pedidas.append((self.path, dict(self.headers), cuerpo))
        if not self.modelos:
            self._json(503, {"error": "No current model is configured", "code": "model_not_loaded"})
            return
        png = base64.b64encode(pv.png_bandas(64, 64, [(1, 2, 3)])).decode()
        self._json(200, {"created": 0, "output_format": "png", "data": [{"b64_json": png}]})


@pytest.fixture
def sd() -> Iterator[str]:
    SdFalso.modelos, SdFalso.pedidas = [{"id": "sd-cpp-local"}], []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), SdFalso)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
    srv.server_close()


def _claves(tmp_path: Path, **conf: str) -> integraciones.Integraciones:
    i = integraciones.Integraciones(tmp_path / "s" / "i.json", catalogo=integraciones_imagen())
    i.guardar("local", dict(conf), datetime.now(UTC))
    return i


def test_guardar_la_direccion_basta_para_generar_y_editar_sin_clave_ni_coste(
    tmp_path: Path, sd: str
) -> None:
    """Si el servidor propio sigue exigiendo clave, pide otra ruta u otro formato, o cuenta
    gasto, la persona no consigue su imagen local."""
    integ = _claves(tmp_path, urlBase=f"{sd}/v1/")
    assert integ.imagen_activa() == "local"
    hecha = imagen.generar(
        "un faro", salida=tmp_path / "out", integraciones=integ, registro_dir=tmp_path / "reg"
    )[0]
    assert hecha.ruta.read_bytes().startswith(pv.PNG_MAGIA) and hecha.coste_usd == 0
    ruta, cabeceras, cuerpo = SdFalso.pedidas[0]
    assert ruta == "/v1/images/generations" and "Authorization" not in cabeceras
    assert json.loads(cuerpo) == {"prompt": "un faro", "n": 1, "size": "1024x1024",
                                  "output_format": "png", "response_format": "b64_json"}  # fmt: skip

    imagen.generar("sin barco", [hecha.ruta], salida=tmp_path / "out", integraciones=integ,
                   registro_dir=tmp_path / "reg")  # fmt: skip
    ruta, cabeceras, cuerpo = SdFalso.pedidas[1]
    assert ruta == "/v1/images/edits"
    assert cabeceras["Content-Type"].startswith("multipart/form-data")
    assert b'name="image[]"' in cuerpo and b"sin barco" in cuerpo


def test_probar_y_generar_dicen_en_llano_que_falta(sd: str) -> None:
    """Si nadie escucha o no hay modelo cargado, sin esto la persona ve un error de Python o un
    «Conectado» falso."""
    with pytest.raises(pv.ErrorProveedor, match="No hay ningún servidor de imágenes escuchando"):
        local.Local("http://127.0.0.1:9").probar()
    assert local.Local(sd).probar() is None
    SdFalso.modelos = []
    with pytest.raises(pv.ErrorProveedor, match="ningún modelo cargado"):
        local.Local(sd).probar()
    with pytest.raises(pv.ErrorProveedor, match="ningún modelo cargado"):
        local.Local(sd).generar(pv.Peticion("x"))


@pytest.mark.parametrize(
    "url",
    [
        "https://203.0.113.5",
        "http://169.254.169.254",
        "file:///etc/passwd",
        "http://u:p@127.0.0.1",
        "127.0.0.1:1234",
    ],
)
def test_una_direccion_de_fuera_no_se_guarda(tmp_path: Path, url: str) -> None:
    """Si se admite, los prompts y las imágenes de referencia salen de la red de la persona."""
    with pytest.raises(ValueError):
        _claves(tmp_path, urlBase=url)


def test_la_red_privada_vale() -> None:
    """Si se rechaza, no se puede usar la GPU de otro equipo de casa."""
    assert local.url_local("http://192.168.1.20:1234/v1") == "http://192.168.1.20:1234"
    vpn = f"http://{ipaddress.IPv4Address(0x64400001)}:1234"  # de 100.64/10 (VPN)
    assert local.url_local(vpn) == vpn
    assert local.url_local("http://[::1]:1234/") == "http://[::1]:1234"


def test_desde_integraciones_se_guarda_la_direccion_y_se_prueba(tmp_path: Path, sd: str) -> None:
    """Si la API sigue pidiendo clave para probar o no devuelve la dirección guardada, la hoja de
    «En este equipo» no se puede completar."""
    crear_config(tmp_path / "config.toml")
    cfg = cargar_config(tmp_path / "config.toml")
    cfg.data_dir, cfg.auth_path = tmp_path / "datos", tmp_path / "auth.json"
    cfg.opencode_claves = tmp_path / "claves" / "opencode.json"
    cfg.push_path = tmp_path / "claves" / "webpush.json"
    crear_usuario(cfg.auth_path, USUARIO, CLAVE)
    app = crear_app(
        Store(tmp_path / "t.db"), None, Auth(cfg.auth_path), cfg,
        static_dir=WEB, usuario=USUARIO, registro=registro_de(cfg),
    )  # fmt: skip
    with TestClient(app, base_url="http://127.0.0.1") as c:
        csrf = c.post("/login", json={"usuario": USUARIO, "password": CLAVE}).json()["csrf"]
        cab = {"x-csrf": csrf}
        mal = c.post(
            "/api/integraciones/local", json={"urlBase": "https://203.0.113.5"}, headers=cab
        )
        assert mal.status_code == 400
        fila = c.post("/api/integraciones/local", json={"urlBase": sd}, headers=cab).json()
        assert (fila["estado"], fila["activo"], fila["urlBase"]) == ("conectado", True, sd)
        prueba = c.post("/api/integraciones/local/probar", headers=cab).json()
        assert prueba["ok"] and sd in prueba["detalle"]
        with _crudo(b"SSH-2.0-OpenSSH_9\r\n") as otro:
            c.post("/api/integraciones/local", json={"urlBase": otro}, headers=cab)
            fallo = c.post("/api/integraciones/local/probar", headers=cab)
        assert fallo.status_code == 200 and fallo.json()["fila"]["estado"] == "error"


@contextmanager
def _crudo(*trozos: bytes, cada_s: float = 0.0) -> Iterator[str]:
    """Un puerto que contesta `trozos` tal cual, con `cada_s` de pausa entre ellos."""
    srv = socket.create_server(("127.0.0.1", 0))

    def atender() -> None:
        with contextlib.suppress(OSError):
            while True:
                c, _ = srv.accept()
                with c:
                    c.recv(65536)
                    for t in trozos:
                        c.sendall(t)
                        time.sleep(cada_s)

    threading.Thread(target=atender, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.getsockname()[1]}"
    finally:
        srv.close()


def test_algo_que_no_habla_http_es_un_error_en_llano() -> None:
    """Si `BadStatusLine` se escapa, «Probar» da un 500 y la ficha se queda en «Conectado»."""
    with _crudo(b"SSH-2.0-OpenSSH_9\r\n") as url:
        with pytest.raises(pv.ErrorProveedor, match="no es un servidor de imágenes"):
            local.Local(url).probar()
        with pytest.raises(pv.ErrorProveedor, match="no es un servidor de imágenes"):
            local.Local(url).generar(pv.Peticion("x"))


def test_un_servidor_que_gotea_no_pasa_del_plazo_total() -> None:
    """Si solo hay plazo por lectura, un byte cada poco deja la petición colgada sin fin."""
    goteo = [b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n", *[b" "] * 100]
    with _crudo(*goteo, cada_s=0.1) as url:
        t0 = time.monotonic()
        with pytest.raises(pv.ErrorProveedor, match="no contesta"):
            local.enviar_local(pv.Solicitud("GET", f"{url}/v1/models", timeout=0.5))
    assert time.monotonic() - t0 < 3


def test_no_conecta_si_el_nombre_pasa_a_apuntar_fuera(
    monkeypatch: pytest.MonkeyPatch, sd: str
) -> None:
    """Si se resuelve otra vez sin validar, un nombre que cambia saca el prompt de la red."""
    respuestas = iter([["127.0.0.1"], ["203.0.113.5"]])
    monkeypatch.setattr(local, "_direcciones", lambda host: next(respuestas))
    servidor = local.Local(sd.replace("127.0.0.1", "gpu.casa"))
    with pytest.raises(pv.ErrorProveedor, match="red privada"):
        servidor.generar(pv.Peticion("secreto"))
    assert SdFalso.pedidas == []
    monkeypatch.setattr(local, "_direcciones", lambda host: ["127.0.0.1"])
    assert servidor.generar(pv.Peticion("x"))  # con la IP validada, conecta


def test_cambiar_de_direccion_borra_la_clave(tmp_path: Path) -> None:
    """Si se conserva, la clave de un servidor se le manda a otro."""
    integ = _claves(tmp_path, urlBase="http://127.0.0.1:1234", clave="secreta-del-primero")
    integ.guardar("local", {"urlBase": "http://127.0.0.1:1234"}, datetime.now(UTC))
    assert integ.proveedor("local")["clave"] == "secreta-del-primero"
    integ.guardar("local", {"urlBase": "http://192.168.1.20:1234"}, datetime.now(UTC))
    assert "clave" not in integ.proveedor("local")


@pytest.mark.skipif(not shutil.which("openssl"), reason="hace falta openssl para el certificado")
def test_el_plazo_total_tambien_corta_con_https(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si se corta el socket de antes de TLS (ya vacío), un servidor https que gotea no acaba."""
    cert, clave = tmp_path / "cert.pem", tmp_path / "clave.pem"
    orden = "openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=local -addext"
    subprocess.run(
        [*orden.split(), "subjectAltName=IP:127.0.0.1", "-keyout", clave, "-out", cert],
        check=True,
        capture_output=True,
    )
    servidor = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    servidor.load_cert_chain(cert, clave)
    de_fiar = ssl.create_default_context(cafile=str(cert))
    monkeypatch.setattr(ssl, "create_default_context", lambda: de_fiar)
    srv = socket.create_server(("127.0.0.1", 0))

    def gotear() -> None:
        with contextlib.suppress(OSError):
            c, _ = srv.accept()
            with servidor.wrap_socket(c, server_side=True) as s:
                s.recv(65536)
                s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n")
                for _ in range(60):
                    time.sleep(0.1)
                    s.sendall(b" ")

    threading.Thread(target=gotear, daemon=True).start()
    url = f"https://127.0.0.1:{srv.getsockname()[1]}/v1/models"
    t0 = time.monotonic()
    with srv, pytest.raises(pv.ErrorProveedor, match="no contesta"):
        local.enviar_local(pv.Solicitud("GET", url, timeout=0.5))
    assert time.monotonic() - t0 < 3
