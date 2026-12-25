"""La extensión Integraciones: rutas con sesión y CSRF, sin claves de vuelta, y los proveedores
que aportan otras extensiones (`Extension.integraciones`)."""

import json
import os
import stat
import urllib.error
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import opencode
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Extension, Registro
from bandeja.integraciones import ErrorIntegracion, Integracion
from bandeja.integraciones_ext import extension
from bandeja.store import Store

PASS = "una-contraseña-larga"
CLAVE = "clave-secreta-4321"
FICHA = {"categoria": "Imágenes", "logo": "uno.svg", "descripcion": "De prueba", "alta": []}


class Entorno:
    def __init__(self, tmp_path: Path, **ext: Any) -> None:
        self.pruebas: list[Any] = []
        self.fallo: str | None = None
        self.credito: dict[str, float] | None = None
        self.store = Store(tmp_path / "t.db")
        crear_usuario(tmp_path / "auth.json", "ana", PASS)
        self.ruta = tmp_path / "cfg" / "integraciones.json"
        self.cfg = Config.model_validate(
            {
                "hosts": ["testserver"],
                "data_dir": str(tmp_path / "datos"),
                "opencode_claves": str(self.ruta),
                "ext": {"integraciones": ext},
            }
        )
        static = tmp_path / "web"
        static.mkdir()
        (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
        propia = Extension(nombre="otra", integraciones=lambda n: [self._integracion()])
        app = crear_app(
            self.store,
            None,  # type: ignore[arg-type]
            Auth(tmp_path / "auth.json"),
            self.cfg,
            static_dir=static,
            usuario="ana",
            registro=Registro([propia, extension(self.cfg)]),
        )
        self.c = TestClient(app, base_url="https://testserver")

    def _integracion(self) -> Integracion:
        def probar(conf: Any) -> tuple[str, Any]:
            self.pruebas.append((conf["clave"], conf.get("modelo")))
            if self.fallo:
                raise ErrorIntegracion(self.fallo)
            return "Conectado.", self.credito

        return Integracion(
            id="uno",
            nombre="Uno",
            tipo="imagen",
            ficha=FICHA,
            modelos={"m1": "Modelo uno", "m2": "Modelo dos"},
            modelo_defecto="m1",
            tope_defecto_eur=30.0,
            activable=True,
            gasto=lambda ahora: {"eur": 2.5, "llamadas": 4},
            probar=probar,
        )

    def login(self) -> str:
        r = self.c.post("/login", json={"usuario": "ana", "password": PASS})
        assert r.status_code == 200
        return str(r.json()["csrf"])

    def post(self, ruta: str, cuerpo: Any, csrf: str) -> Any:
        return self.c.post(ruta, json=cuerpo, headers={"x-csrf": csrf})


@pytest.fixture
def e(tmp_path: Path) -> Entorno:
    return Entorno(tmp_path)


def _fila(cuerpo: dict[str, Any], id_: str) -> dict[str, Any]:
    return next(f for f in cuerpo["proveedores"] if f["id"] == id_)


def test_aporta_su_vista_bajo_demanda_y_las_herramientas_de_gmail() -> None:
    ext = extension(Config())
    assert [(v.id, v.demanda) for v in ext.vistas] == [
        ("integraciones", "integraciones"),
        ("integraciones-primer", None),  # al entrar: sus filas del primer uso
    ]
    assert ext.estaticos is not None and (ext.estaticos / "integraciones.js").is_file()
    assert (ext.estaticos / "integraciones.css").is_file()
    assert ext.herramientas_mcp == ("bandeja.correo_mcp:HERRAMIENTAS",)


def test_sin_sesion_401_y_sin_csrf_403(e: Entorno) -> None:
    assert e.c.get("/api/integraciones").status_code == 401
    assert e.c.post("/api/integraciones/uno", json={"clave": CLAVE}).status_code == 401
    e.login()
    assert e.c.post("/api/integraciones/uno", json={"clave": CLAVE}).status_code == 403
    assert e.c.delete("/api/integraciones/uno").status_code == 403
    assert e.c.post("/api/integraciones/uno/probar").status_code == 403
    assert not e.ruta.exists()


def test_alta_enmascara_y_guarda_0600(e: Entorno) -> None:
    csrf = e.login()
    r = e.post("/api/integraciones/uno", {"clave": CLAVE, "activo": True, "topeEur": 15}, csrf)
    assert r.status_code == 200, r.text
    assert CLAVE not in r.text
    fila = r.json()
    assert fila["clave"] == "…4321" and fila["estado"] == "conectado" and fila["activo"] is True
    assert stat.S_IMODE(os.stat(e.ruta).st_mode) == 0o600
    listado = e.c.get("/api/integraciones")
    assert listado.status_code == 200 and CLAVE not in listado.text
    assert "no-store" in listado.headers["cache-control"]
    assert _fila(listado.json(), "uno")["topeEur"] == 15


def test_listado_con_claude_de_solo_lectura_el_catalogo_y_el_gasto(e: Entorno) -> None:
    e.store.set(
        "uso",
        "claude",
        {
            "windows": {"seven_day": {"utilization": 0.42, "resetsAt": "2099-01-01T00:00:00Z"}},
            "at": "2026-11-24T09:00:00Z",
        },
        None,
    )
    e.login()
    cuerpo = e.c.get("/api/integraciones").json()
    assert [f["id"] for f in cuerpo["proveedores"]] == [
        "claude",
        "atomic",
        "ollama",
        "uno",
        "opencode-go",
        "opencode",
        "gmail",
    ]
    claude = _fila(cuerpo, "claude")
    assert claude["soloLectura"] is True and claude["estado"] == "conectado"
    assert claude["uso"]["semanal"] == 0.42 and claude["alta"] == []
    uno = _fila(cuerpo, "uno")
    assert uno["gastoMesEur"] == 2.5 and uno["llamadasMes"] == 4 and uno["estado"] == "sin-clave"
    logos = Path(__file__).parents[1] / "src" / "bandeja" / "integraciones_web" / "logos"
    for f in cuerpo["proveedores"]:
        assert f["categoria"] and f["descripcion"], f["id"]
        assert f["color"] is None or f["color"].startswith("#")
        for p in f["alta"]:
            assert p["enlace"] is None or p["enlace"].startswith("https://")
        if f["id"] != "uno":  # el logo de la de prueba no existe: es de otra extensión
            assert (logos / f["logo"]).is_file() and f["logoUrl"].startswith("/ext/integraciones/")


def test_activar_uno_apaga_el_otro_solo_entre_activables(e: Entorno) -> None:
    csrf = e.login()
    e.post("/api/integraciones/uno", {"clave": CLAVE, "activo": True}, csrf)
    e.post("/api/integraciones/opencode", {"clave": "oc-abcdefgh1234"}, csrf)
    cuerpo = e.c.get("/api/integraciones").json()
    assert _fila(cuerpo, "uno")["activo"] is True  # una clave de OpenCode no lo toca


@pytest.mark.parametrize(
    ("ruta", "cuerpo", "estado"),
    [
        ("/api/integraciones/midjourney", {"clave": CLAVE}, 404),
        ("/api/integraciones/claude", {"clave": CLAVE}, 400),
        ("/api/integraciones/uno", {"clave": "con espacios"}, 400),
        ("/api/integraciones/uno", {"topeEur": -1}, 400),
        ("/api/integraciones/uno", {"activo": True}, 400),
        ("/api/integraciones/uno", {"modelo": "m9"}, 400),
        ("/api/integraciones/uno", ["no", "objeto"], 400),
        ("/api/integraciones/opencode", {"topeEur": 5}, 400),
        ("/api/integraciones/gmail", {"topeEur": 5}, 400),
    ],
)
def test_alta_invalida(e: Entorno, ruta: str, cuerpo: Any, estado: int) -> None:
    csrf = e.login()
    r = e.post(ruta, cuerpo, csrf)
    assert r.status_code == estado, r.text


def test_probar_sin_clave_es_un_error_claro(e: Entorno) -> None:
    csrf = e.login()
    r = e.post("/api/integraciones/uno/probar", {}, csrf)
    assert r.status_code == 400 and "clave" in r.json()["detalle"]
    assert e.post("/api/integraciones/claude/probar", {}, csrf).status_code == 400
    assert e.post("/api/integraciones/nadie/probar", {}, csrf).status_code == 404
    assert e.pruebas == []


def test_probar_bien_y_mal_con_credito(e: Entorno) -> None:
    csrf = e.login()
    e.post("/api/integraciones/uno", {"clave": CLAVE, "modelo": "m2"}, csrf)
    r = e.post("/api/integraciones/uno/probar", {}, csrf)
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["credito"] is None
    assert r.json()["fila"]["estado"] == "conectado" and r.json()["fila"]["probadoAt"]
    assert e.pruebas == [(CLAVE, "m2")]
    e.credito = {"limiteUsd": 30.0, "restanteUsd": 29.83, "usadoUsd": 0.17}
    assert e.post("/api/integraciones/uno/probar", {}, csrf).json()["credito"] == e.credito
    e.fallo = "uno respondió 401: clave mala"
    r = e.post("/api/integraciones/uno/probar", {}, csrf)
    assert r.status_code == 200 and r.json()["ok"] is False and r.json()["credito"] is None
    assert "401" in r.json()["detalle"] and CLAVE not in r.text
    assert r.json()["fila"]["estado"] == "error"


def test_desconectar_borra_la_clave(e: Entorno) -> None:
    csrf = e.login()
    e.post("/api/integraciones/uno", {"clave": CLAVE, "activo": True}, csrf)
    r = e.c.delete("/api/integraciones/uno", headers={"x-csrf": csrf})
    assert r.status_code == 200 and r.json()["estado"] == "sin-clave"
    assert CLAVE not in e.ruta.read_text("utf-8")
    assert "uno" not in json.loads(e.ruta.read_text("utf-8"))["proveedores"]


def test_no_arranca_si_las_integraciones_caen_dentro_de_un_repo(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="fuera"):
        Entorno(tmp_path, prohibidas=[str(tmp_path / "cfg")])


# --- OpenCode: solo clave, se prueba con su propio adaptador ---------------------------

USO_GO = {"usage": {"monthly": {"status": "ok", "percent": 40, "resetsAt": "2026-12-31T00:00:00Z"}}}


def test_opencode_alta_prueba_y_listado(e: Entorno, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(opencode, "_fetch_http", lambda url, clave, cuerpo=None: USO_GO)
    csrf = e.login()
    r = e.post("/api/integraciones/opencode-go", {"clave": "oc-secreta-7777"}, csrf)
    assert r.status_code == 200 and "oc-secreta-7777" not in r.text
    assert r.json()["tipo"] == "modelos" and r.json()["clave"] == "…7777"
    p = e.post("/api/integraciones/opencode-go/probar", None, csrf).json()
    assert p["ok"] and "40 %" in p["detalle"] and p["fila"]["detalle"] == p["detalle"]
    assert e.pruebas == []  # no pasó por el proveedor de la otra extensión


def test_opencode_prueba_con_clave_mala(e: Entorno, monkeypatch: pytest.MonkeyPatch) -> None:
    def fetch(url: str, clave: str | None, cuerpo: Any = None) -> Any:
        raise urllib.error.HTTPError(url, 401, "x", None, None)  # type: ignore[arg-type]

    monkeypatch.setattr(opencode, "_fetch_http", fetch)
    csrf = e.login()
    e.post("/api/integraciones/opencode-go", {"clave": "oc-secreta-7777"}, csrf)
    p = e.post("/api/integraciones/opencode-go/probar", None, csrf).json()
    assert not p["ok"] and "caducado" in p["detalle"] and p["fila"]["estado"] == "error"
