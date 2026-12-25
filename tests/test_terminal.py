"""La pestaña «Terminal»: una shell real detrás del login y el CSRF de la bandeja."""

import asyncio
import base64
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store
from bandeja.terminal import MAX_TERMINALES, Terminales, extension

PASS = "una-contraseña-larga"


@pytest.fixture
def web(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, dict[str, str]]]:
    monkeypatch.setenv("SHELL", "/bin/bash")
    monkeypatch.setenv("HOME", str(tmp_path))
    auth_path = tmp_path / "auth.json"
    crear_usuario(auth_path, "ana", PASS)
    cfg = Config.model_validate({"hosts": ["testserver"]})
    static = tmp_path / "web"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    ext = extension()
    app = crear_app(
        Store(tmp_path / "t.db"),
        object(),
        Auth(auth_path),
        cfg,
        static_dir=static,
        usuario="ana",
        registro=Registro([ext]),
    )
    with TestClient(app, base_url="https://testserver") as c:
        csrf = str(c.post("/login", json={"usuario": "ana", "password": PASS}).json()["csrf"])
        yield c, {"x-csrf": csrf}
        csrf = str(c.post("/login", json={"usuario": "ana", "password": PASS}).json()["csrf"])
        for t in c.get("/api/terminal").json()["terminales"]:
            c.post(f"/api/terminal/{t['id']}/cerrar", json={}, headers={"x-csrf": csrf})


def _leer(c: TestClient, tid: str, **kw: Any) -> tuple[str, int, int | None]:
    """Todo lo que sale hasta que la shell termina: (texto, última posición, código)."""
    texto, pos, codigo = b"", 0, None
    evento = ""
    with c.stream("GET", f"/api/terminal/{tid}/salida", **kw) as r:
        for linea in r.iter_lines():
            if linea.startswith("event:"):
                evento = linea[6:].strip()
            elif linea.startswith("data:"):
                d = json.loads(linea[5:])
                if evento == "fin":
                    codigo = d["codigo"]
                    break
                texto += base64.b64decode(d["d"])
                pos = d["n"]
    return texto.decode("utf-8", "replace"), pos, codigo


def test_sin_sesion_no_hay_terminal(web: Any) -> None:
    c, _ = web
    c.cookies.clear()
    assert c.get("/api/terminal").status_code == 401
    assert c.post("/api/terminal", json={}).status_code == 401


def test_escribir_pide_csrf(web: Any) -> None:
    c, _ = web
    assert c.post("/api/terminal", json={}).status_code == 403


def test_la_vista_se_anuncia_en_yo(web: Any) -> None:
    c, _ = web
    vistas = {v["id"]: v for v in c.get("/api/yo").json()["vistas"]}
    assert vistas["terminal"]["script"].startswith("/ext/terminal/terminal.js?v=")
    for fichero in ("terminal.js", "terminal.css", "xterm.js", "xterm.css", "addon-fit.js"):
        assert c.get(f"/ext/terminal/{fichero}").status_code == 200, fichero


def test_una_shell_de_verdad_ejecuta_y_termina(web: Any, tmp_path: Path) -> None:
    c, h = web
    r = c.post("/api/terminal", json={"filas": 30, "columnas": 100}, headers=h)
    assert r.status_code == 201
    tid = r.json()["id"]
    assert r.json()["cwd"] == str(tmp_path)
    assert [t["id"] for t in c.get("/api/terminal").json()["terminales"]] == [tid]
    # 42 solo sale si la shell calculó: el eco de lo tecleado lleva «$((6*7))».
    entrada = {"d": "echo calculado=$((6*7)); stty size; exit 3\n"}
    assert c.post(f"/api/terminal/{tid}/entrada", json=entrada, headers=h).status_code == 200
    texto, _, codigo = _leer(c, tid)
    assert "calculado=42" in texto
    assert "30 100" in texto  # el tamaño que pidió la web llegó al pty
    assert codigo == 3
    # Con la shell terminada ya no se teclea.
    assert c.post(f"/api/terminal/{tid}/entrada", json={"d": "x"}, headers=h).status_code == 409


def test_al_reconectar_solo_llega_lo_nuevo(web: Any) -> None:
    """El flujo repite desde la posición que pide el navegador (`Last-Event-ID`)."""
    c, h = web
    tid = c.post("/api/terminal", json={}, headers=h).json()["id"]
    c.post(f"/api/terminal/{tid}/entrada", json={"d": "printf 'AAA\\nBBB\\n'; exit\n"}, headers=h)
    todo, _, _ = _leer(c, tid)
    corte = todo.encode().rindex(b"BBB")
    resto, _, _ = _leer(c, tid, headers={"last-event-id": str(corte)})
    assert resto.startswith("BBB") and "AAA" not in resto


def test_redimensionar_y_cerrar(web: Any) -> None:
    c, h = web
    tid = c.post("/api/terminal", json={}, headers=h).json()["id"]
    assert (
        c.post(
            f"/api/terminal/{tid}/tamano", json={"filas": 10, "columnas": 50}, headers=h
        ).status_code
        == 200
    )
    assert c.post(f"/api/terminal/{tid}/cerrar", json={}, headers=h).status_code == 200
    assert c.get("/api/terminal").json()["terminales"] == []
    assert c.post(f"/api/terminal/{tid}/cerrar", json={}, headers=h).status_code == 404


def test_carpeta_desconocida_y_limite(web: Any) -> None:
    c, h = web
    assert c.post("/api/terminal", json={"carpeta": "../etc"}, headers=h).status_code == 400
    for _ in range(MAX_TERMINALES):
        assert c.post("/api/terminal", json={}, headers=h).status_code == 201
    r = c.post("/api/terminal", json={}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "demasiadas"


def test_una_entrada_enorme_se_rechaza(web: Any) -> None:
    c, h = web
    tid = c.post("/api/terminal", json={}, headers=h).json()["id"]
    r = c.post(f"/api/terminal/{tid}/entrada", json={"d": "a" * (64 * 1024 + 1)}, headers=h)
    assert r.status_code == 413
    assert c.post(f"/api/terminal/{tid}/entrada", json={"d": 5}, headers=h).status_code == 400


def test_las_inactivas_se_apagan(tmp_path: Path) -> None:
    async def caso() -> None:
        hora = [0.0]
        ts = Terminales(reloj=lambda: hora[0], inactiva_s=100)
        t = ts.abrir("x", tmp_path, "/bin/bash", 24, 80)
        pid = t.proceso.pid
        hora[0] = 50
        ts.limpiar()
        assert ts.lista() == [t]
        hora[0] = 200
        ts.limpiar()
        assert ts.lista() == []
        await asyncio.sleep(0.6)
        assert t.proceso.poll() is not None, pid

    asyncio.run(caso())


def test_un_pegado_grande_llega_entero(web: Any) -> None:
    """Más de lo que cabe de una vez en el pty: la cola lo va metiendo, no pierde nada."""
    c, h = web
    tid = c.post("/api/terminal", json={}, headers=h).json()["id"]
    c.post(f"/api/terminal/{tid}/entrada", json={"d": "stty -echo; cat | wc -c\n"}, headers=h)
    cuerpo = ("x" * 99 + "\n") * 500  # 50 000 bytes
    assert c.post(f"/api/terminal/{tid}/entrada", json={"d": cuerpo}, headers=h).status_code == 200
    c.post(f"/api/terminal/{tid}/entrada", json={"d": "\x04"}, headers=h)  # Ctrl+D: fin de `cat`
    c.post(f"/api/terminal/{tid}/entrada", json={"d": "exit\n"}, headers=h)
    texto, _, _ = _leer(c, tid)
    assert "50000" in texto


def test_la_shell_no_hereda_lo_del_servidor(web: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """La clave de API es del usuario y sí pasa a su shell."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secreta")
    monkeypatch.setenv("VIRTUAL_ENV", "/srv/venv")
    monkeypatch.setenv("BANDEJA_CONFIG", "/srv/config.toml")
    monkeypatch.setenv("PATH", f"/srv/venv/bin:{__import__('os').environ['PATH']}")
    c, h = web
    tid = c.post("/api/terminal", json={}, headers=h).json()["id"]
    orden = "echo K=${ANTHROPIC_API_KEY:-no} V=${VIRTUAL_ENV:-no} B=${BANDEJA_CONFIG:-no}; "
    c.post(
        f"/api/terminal/{tid}/entrada",
        json={
            "d": orden + "case $PATH in *srv/venv*) echo PATHMAL;; *) echo PATHBIEN;; esac; exit\n"
        },
        headers=h,
    )
    texto, _, _ = _leer(c, tid)
    assert (
        "K=sk-secreta V=no B=no" in texto and "\r\nPATHBIEN" in texto and "\r\nPATHMAL" not in texto
    )


def test_una_shell_que_sale_con_un_trabajo_de_fondo_se_da_por_terminada(tmp_path: Path) -> None:
    async def caso() -> None:
        ts = Terminales()
        t = ts.abrir("x", tmp_path, "/bin/bash", 24, 80)
        ts.escribir(t.id, b"sleep 30 & exit 5\n")
        for _ in range(50):
            await asyncio.sleep(0.1)
            ts.revisar(t)
            if t.codigo is not None:
                break
        assert t.codigo == 5
        ts.cerrar_todas()

    asyncio.run(caso())


def test_por_el_tunel_de_cloudflare_la_terminal_da_403_claro(web: Any) -> None:
    """Una shell en el PC solo se abre por Tailscale: con cabeceras `cf-*`, 403 en toda ruta."""
    c, csrf = web
    cf = {"cf-connecting-ip": "198.51.100.4", "cf-ray": "abc"}
    r = c.get("/api/terminal", headers=cf)
    assert r.status_code == 403
    assert r.json()["error"] == "tunel"
    assert "La terminal solo se abre por Tailscale" in r.json()["detalle"]
    assert c.post("/api/terminal", json={}, headers={**csrf, **cf}).status_code == 403
    assert c.get("/api/terminal/x/salida", headers=cf).status_code == 403
    assert (
        c.post("/api/terminal/x/entrada", json={"d": "ls"}, headers={**csrf, **cf}).status_code
        == 403
    )
    # y no se abrió nada
    assert c.get("/api/terminal").json()["terminales"] == []


def test_sin_cabeceras_cf_la_terminal_funciona(web: Any) -> None:
    c, csrf = web
    assert c.get("/api/terminal").status_code == 200
    r = c.post("/api/terminal", json={"carpeta": "casa"}, headers=csrf)
    assert r.status_code == 201
