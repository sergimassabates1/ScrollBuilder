"""Valorar de un toque: guardar, cambiar y quitar; leerlas; cuándo se puede pedir; no pisar a otra
extensión que ya valore; y la web (tests/js/valorar.test.js)."""

import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from bandeja import valoraciones
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Extension, Nucleo, Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

NODE = shutil.which("node")
PASS = "una-contraseña-larga"
AHORA = datetime(2026, 1, 15, 12, tzinfo=UTC)


def test_like_dislike_cambiar_y_quitar_por_la_api(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    store.set("sessions", "s1", {"scope": "proy-a"}, None)
    crear_usuario(tmp_path / "auth.json", "ana", PASS)
    cfg = Config.model_validate({"hosts": ["testserver"], "data_dir": str(tmp_path / "datos")})
    static = tmp_path / "web"
    static.mkdir()
    registro = Registro([extension(cfg)])
    (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    app = crear_app(
        store,
        None,  # type: ignore[arg-type]
        Auth(tmp_path / "auth.json"),
        cfg,
        static_dir=static,
        usuario="ana",
        registro=registro,
    )
    with TestClient(app, base_url="https://testserver") as c:
        assert c.get("/api/valoraciones").status_code == 401
        csrf = c.post("/login", json={"usuario": "ana", "password": PASS}).json()["csrf"]
        h = {"x-csrf": csrf}
        que = {"tipo": "visual", "id": "abc"}

        def votar(voto: str | None, **mas: str) -> int:
            cuerpo = {"que": que, "voto": voto, **mas}
            return c.post("/api/valoraciones", json=cuerpo, headers=h).status_code

        assert votar("dislike", comentario="más grande", sesion="s1", clase="imagen") == 200
        (v,) = valoraciones.recientes(store, "proy-a")
        assert (v["voto"], v["comentario"], v["clase"]) == ("dislike", "más grande", "imagen")
        assert valoraciones.recientes(store, "otro") == []
        # cambiarla la sustituye (con su comentario, también en un like) y no pierde el proyecto
        assert votar("like", comentario="así, perfecto") == 200
        (v,) = c.get("/api/valoraciones").json()["valoraciones"]
        assert (v["voto"], v["comentario"], v["proyecto"]) == ("like", "así, perfecto", "proy-a")
        assert votar(None) == 200
        assert valoraciones.recientes(store) == []
        assert votar("5") == 400


def test_el_comentario_no_tiene_tope(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    largo = "x" * 5000
    valoraciones.apuntar(
        store,
        {"que": {"tipo": "carta", "id": "c1"}, "voto": "like", "comentario": largo},
        ahora=AHORA,
    )
    (v,) = valoraciones.recientes(store)
    assert v["comentario"] == largo


def test_cuando_puede_claude_pedir_nota() -> None:
    def motivo(valoradas: list[dict], peticiones: list[dict], sesion: str = "s1") -> str | None:
        return valoraciones.motivo_para_no_pedir(
            clase="imagen",
            sesion=sesion,
            valoraciones=valoradas,
            peticiones=peticiones,
            ahora=AHORA,
        )

    hace = lambda dias: (AHORA - timedelta(days=dias)).isoformat()  # noqa: E731
    assert (
        motivo([{"clase": "imagen", "at": hace(8)}, {"clase": "video", "at": hace(1)}], []) is None
    )
    assert motivo([{"clase": "imagen", "at": hace(6)}], [])
    assert motivo([], [{"sesion": "s1", "at": hace(2)}])
    tres = [{"sesion": f"o{i}", "at": hace(0)} for i in range(3)]
    assert motivo([], tres)
    assert motivo([], tres[:2]) is None


def test_se_aparta_si_otra_extension_ya_valora(tmp_path: Path) -> None:
    """Una instalación con su propio sistema de valoraciones no cambia al actualizar."""
    cfg = Config.model_validate({"data_dir": str(tmp_path)})
    propia = Extension(nombre="propia", puede_pedir_nota=lambda *_: None)
    nucleo = Nucleo(store=Store(tmp_path / "t.db"), cfg=cfg)
    nucleo.protegido = lambda _: lambda fn: fn
    nucleo.leer_json = nucleo.ahora = lambda: None  # type: ignore[assignment,return-value]
    ya_hay = [{"sesion": "s1"}]

    nucleo.registro = Registro([extension(cfg)])
    assert valoraciones.rutas(nucleo)
    assert nucleo.registro.puede_pedir_nota(nucleo, "s1", "imagen", ya_hay)

    nucleo.registro = Registro([propia, extension(cfg)])
    assert valoraciones.rutas(nucleo) == []
    assert nucleo.registro.puede_pedir_nota(nucleo, "s1", "imagen", ya_hay) is None


@pytest.mark.skipif(NODE is None, reason="sin node")
def test_valorar_node_test() -> None:
    js = Path(__file__).parent / "js" / "valorar.test.js"
    r = subprocess.run(
        [str(NODE), "--test", str(js)], capture_output=True, text=True, check=False, timeout=120
    )
    assert r.returncode == 0, r.stdout + r.stderr
