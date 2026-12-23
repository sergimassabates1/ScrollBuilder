"""Conectar un móvil con un QR: el código es una llave de entrada (un uso, 10 minutos, solo con
sesión para crearlo, sin rastro en el log ni en el store) y el host sale del acceso comprobado."""

import io
import json
import logging
import sys
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from starlette.testclient import TestClient
from test_acceso import PASS, SistemaFalso, _login, _post

from bandeja import movil, movil_cli
from bandeja.acceso import Acceso
from bandeja.app import COOKIE, crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.store import Store

DNS = "pc.mi-red.ts.net"


class Reloj:
    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora


@pytest.fixture
def entorno(tmp_path: Path) -> tuple[TestClient, Acceso, Store]:
    store = Store(tmp_path / "t.db")
    carpeta = tmp_path / "cfg"
    crear_usuario(carpeta / "auth.json", "ana", PASS)
    cfg = Config.model_validate({"hosts": ["testserver"], "auth_path": str(carpeta / "auth.json")})
    static = tmp_path / "web"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    (static / "movil.html").write_text("<!doctype html><title>Móvil</title>")
    acceso = Acceso(carpeta, 8790, SistemaFalso(), espera=lambda s: None, reintentos=1)
    app = crear_app(
        store,
        object(),  # type: ignore[arg-type]
        Auth(carpeta / "auth.json"),
        cfg,
        static_dir=static,
        usuario="ana",
        acceso=acceso,
    )
    return TestClient(app, base_url="https://testserver"), acceso, store


def _codigo(c: TestClient, h: dict[str, str]) -> str:
    r = _post(c, h, "/api/movil")
    assert r.status_code == 200, r.text
    return urlsplit(r.json()["url"]).fragment


def _con_tailscale(c: TestClient, acceso: Acceso) -> dict[str, str]:
    h = _login(c)
    assert _post(c, h, "/api/acceso", modo="tailscale").status_code == 200
    acceso.esperar()
    return h


def _telefono(c: TestClient) -> TestClient:
    return TestClient(c.app, base_url=f"https://{DNS}")


def test_el_codigo_caduca_y_vale_una_sola_vez() -> None:
    reloj = Reloj()
    m = movil.Movil(reloj)
    codigo, caduca = m.crear()
    assert len(codigo) >= 43 and caduca == reloj.ahora + 600
    assert m.canjear(codigo, "a") == "ok"
    assert m.canjear(codigo, "a") == "mal"
    codigo, _ = m.crear()
    reloj.ahora += 600
    assert m.canjear(codigo, "a") == "mal"


def test_un_codigo_nuevo_anula_el_anterior() -> None:
    m = movil.Movil()
    viejo, _ = m.crear()
    nuevo, _ = m.crear()
    assert m.canjear(viejo, "a") == "mal"
    assert m.canjear(nuevo, "a") == "ok"


def test_solo_se_guarda_el_hash() -> None:
    m = movil.Movil()
    codigo, _ = m.crear()
    assert codigo not in repr(m.__dict__) and codigo.encode() not in repr(m.__dict__).encode()


def _canje(
    m: movil.Movil, codigo: str, barrera: threading.Barrier, salida: list[str], i: int
) -> None:
    barrera.wait()
    salida.append(m.canjear(codigo, str(i)))


def test_dos_canjes_a_la_vez_solo_entra_uno() -> None:
    for _ in range(50):
        m = movil.Movil()
        codigo, _caduca = m.crear()
        salida: list[str] = []
        barrera = threading.Barrier(4)

        hilos = [
            threading.Thread(target=_canje, args=(m, codigo, barrera, salida, i)) for i in range(4)
        ]
        for t in hilos:
            t.start()
        for t in hilos:
            t.join()
        assert salida.count("ok") == 1


def test_limite_de_intentos_por_ip_y_global() -> None:
    reloj = Reloj()
    m = movil.Movil(reloj)
    codigo, _ = m.crear()
    for _ in range(movil.FALLOS_MAX):
        assert m.canjear("no", "a") == "mal"
    assert m.canjear("no", "a") == "bloqueado"
    for i in range(movil.FALLOS_GLOBAL_MAX - movil.FALLOS_MAX):
        assert m.canjear("no", f"b{i}") == "mal"
    assert m.canjear("no", "c") == "bloqueado"
    assert m.canjear(codigo, "a") == "ok"  # el límite es para los fallos: el bueno entra


def test_el_limite_agrupa_ipv6_por_64() -> None:
    m = movil.Movil()
    for i in range(movil.FALLOS_MAX):
        assert m.canjear("no", f"2001:db8::{i + 1}") == "mal"
    assert m.canjear("no", "2001:db8::99") == "bloqueado"


def test_sin_login_o_sin_csrf_no_se_crea(entorno: Any) -> None:
    c, acceso, _ = entorno
    assert c.post("/api/movil", json={}).status_code == 401
    assert c.get("/api/movil").status_code == 401
    _con_tailscale(c, acceso)
    assert c.post("/api/movil", json={}).status_code == 403


def test_solo_con_un_acceso_comprobado_y_con_su_host(entorno: Any) -> None:
    c, acceso, _ = entorno
    h = _login(c)
    r = _post(c, h, "/api/movil")
    assert r.status_code == 400 and "Tailscale" in r.json()["detalle"]
    h = _con_tailscale(c, acceso)
    # Ni el Host ni las cabeceras de la petición deciden a dónde manda el QR.
    r = c.post("/api/movil", json={}, headers={**h, "x-forwarded-host": "malo.example"})
    d = r.json()
    assert d["host"] == DNS
    assert d["url"].startswith(f"https://{DNS}/movil#")
    assert d["qr"].startswith("data:image/svg+xml")
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert c.get("/api/acceso").json()["hostMovil"] == DNS


def test_el_canje_abre_una_sesion_normal_avisa_y_no_se_repite(entorno: Any) -> None:
    c, acceso, _ = entorno
    h = _con_tailscale(c, acceso)
    codigo = _codigo(c, h)
    movil_ = _telefono(c)
    pagina = movil_.get("/movil")
    assert pagina.status_code == 200
    assert pagina.headers["cache-control"] == "no-store"
    assert pagina.headers["referrer-policy"] == "no-referrer"
    assert "script-src 'self'" in pagina.headers["content-security-policy"]
    r = movil_.post("/movil/canje", json={"codigo": codigo}, headers={"user-agent": "x iPhone y"})
    assert r.status_code == 200, r.text
    galleta = r.headers["set-cookie"].lower()
    for bandera in (f"{COOKIE}=", "httponly", "secure", "samesite=strict", "max-age="):
        assert bandera in galleta
    assert r.headers["cache-control"] == "no-store"
    assert movil_.get("/api/yo").status_code == 200
    aviso = c.get("/api/movil").json()["conectado"]
    assert aviso["aparato"] == "iPhone" and aviso["id"] == r.headers["x-movil-aviso"]
    assert _post(c, h, "/api/movil/visto", id=aviso["id"]).status_code == 200
    assert c.get("/api/movil").json()["conectado"] is None
    otra = _telefono(c).post("/movil/canje", json={"codigo": codigo})
    assert otra.status_code == 401 and "set-cookie" not in otra.headers


def test_el_canje_rechaza_lo_que_no_es_json_y_frena_tras_varios_fallos(entorno: Any) -> None:
    c, acceso, _ = entorno
    h = _con_tailscale(c, acceso)
    codigo = _codigo(c, h)
    t = _telefono(c)
    texto = json.dumps({"codigo": codigo})
    r = t.post("/movil/canje", content=texto, headers={"content-type": "text/plain"})
    assert r.status_code == 400
    for malo in ["x", "\ud800", 3, None, "y"]:
        cuerpo = json.dumps({"codigo": malo})
        r = t.post("/movil/canje", content=cuerpo, headers={"content-type": "application/json"})
        assert r.status_code == 401 and r.json() == {"error": movil.NO_VALE}
    assert t.post("/movil/canje", json={"codigo": "z"}).status_code == 429
    for enorme in ["[" * 100_000, "[" * 1000, "[1]", json.dumps({"codigo": "x" * 2000})]:
        r = t.post("/movil/canje", content=enorme, headers={"content-type": "application/json"})
        assert r.status_code in (400, 429), r.text
    assert t.post("/movil/canje", json={"codigo": codigo}).status_code == 200


def test_el_codigo_no_queda_en_los_registros_ni_en_el_store(
    entorno: Any, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    c, acceso, _store = entorno
    h = _con_tailscale(c, acceso)
    caplog.set_level(logging.DEBUG)
    # Con `X-Cid` la respuesta se guardaría: se rechaza antes de crear nada.
    r = c.post("/api/movil", json={}, headers={**h, "x-cid": "abcdefgh12345678"})
    assert r.status_code == 400
    codigo = _codigo(c, h)
    t = _telefono(c)
    t.post("/movil/canje", json={"codigo": codigo})
    t.post("/movil/canje", json={"codigo": codigo})  # el rechazo también se registra
    assert "rechazado" in caplog.text
    assert codigo not in caplog.text
    for f in tmp_path.rglob("*"):
        if f.is_file():
            assert codigo.encode() not in f.read_bytes(), f


def test_la_cli_sin_terminal_no_hace_nada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("una-contraseña\n"))
    assert movil_cli.main(Config.model_validate({"auth_path": str(tmp_path / "a.json")})) == 2
    assert "terminal" in capsys.readouterr().err
