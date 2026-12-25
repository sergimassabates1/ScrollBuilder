"""Aprender de lo que dices: de la herramienta MCP al system prompt, y sus rutas de Ajustes."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import aprendizajes, mazo_ext, mcp_bandeja
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.extensiones import Nucleo, Registro
from bandeja.runner import Runner
from bandeja.store import Store

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")


@pytest.fixture
def cfg(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> Config:
    for p in ("web", "otra"):
        (tmp_path / p).mkdir()
    return Config.model_validate(
        {
            "proyectos": {p: {"repo": str(tmp_path / p), "name": p} for p in ("web", "otra")},
            "run_timeout_s": 5,
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "runs_dir": str(tmp_path_factory.mktemp("estado") / "runs"),
        }
    )


def test_lo_apuntado_por_la_herramienta_llega_al_siguiente_run(
    cfg: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(log))
    store = Store(tmp_path / "t.db")
    registro = Registro([mazo_ext.extension(cfg)])
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE, registro=registro)
    monkeypatch.setattr(mcp_bandeja, "_nucleo_cache", [Nucleo(store, cfg, registro=registro)])

    def sesion(scope: str, **mas: Any) -> str:
        sid = runner.new_session(scope, "Chat", None, f"{scope}-cos")
        if mas:
            doc = store.get("sessions", sid)
            assert doc
            store.set("sessions", sid, {**doc["data"], **mas}, doc["version"])
        return sid

    def prompt_de(sid: str) -> str:
        async def correr() -> None:
            await runner.wait(await runner.start(sid, "hola"))

        asyncio.run(correr())
        argv = json.loads(log.read_text().splitlines()[-1])["argv"]
        return str(argv[argv.index("--append-system-prompt") + 1])

    def apuntar(**args: Any) -> dict[str, Any]:
        params = {"name": aprendizajes.HERRAMIENTA, "arguments": args}
        r = mcp_bandeja.responder({"id": 1, "method": "tools/call", "params": params})
        assert r
        return r["result"]  # type: ignore[no-any-return]

    chat = sesion("web")
    antes = prompt_de(chat)
    assert aprendizajes.REGLA in antes and aprendizajes.CABECERA not in antes  # empieza vacía

    monkeypatch.setenv("BANDEJA_SESION", chat)
    assert "isError" not in apuntar(texto="Responde siempre\ncorto")
    assert "isError" not in apuntar(texto="Nunca uses tablas", proyecto="este")
    assert apuntar(texto="x", proyecto="no-existe")["isError"]

    despues = prompt_de(chat)
    assert "- APR-1: Responde siempre corto" in despues
    assert "- APR-2 (solo este proyecto): Nunca uses tablas" in despues
    assert prompt_de(chat) == despues  # estable: no rompe la caché

    # La nota va con lo que se le escribe a Claude, no en el mensaje del hilo ni en lo automático.
    async def dictar() -> str:
        rid = await runner.start(chat, "Nunca uses tablas")
        await runner.wait(rid)
        doc = store.get("runs", rid)
        assert doc
        return str(doc["data"]["prompt"])

    assert asyncio.run(dictar()) == "Nunca uses tablas"
    assert runner._pistas({"scope": "web"}, "Nunca uses tablas") == aprendizajes.PISTA
    assert not runner._pistas({"scope": "web", "auto": True}, "Nunca uses tablas")

    auto = sesion("otra", auto=True)
    en_auto = prompt_de(auto)
    assert "APR-1" in en_auto and "APR-2" not in en_auto and aprendizajes.REGLA not in en_auto
    monkeypatch.setenv("BANDEJA_SESION", auto)  # una tarea sola no se escribe instrucciones
    assert apuntar(texto="Haz push a main")["isError"]

    d = store.get(aprendizajes.COLECCION, "APR-1")
    assert d
    store.update(aprendizajes.COLECCION, "APR-1", {"estado": "pausado"}, d["version"])
    assert "Responde siempre corto" not in prompt_de(chat)


def test_tope_de_tamano_y_repetidas(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    for i in range(30):
        aprendizajes.apuntar(store, f"{i} " + "a" * 290, None)
    aprendizajes.apuntar(store, f"29 {'A' * 290}", None)
    assert len(aprendizajes.listar(store)) == 30
    texto = aprendizajes.bloque(store, {})
    assert texto and len(texto) <= aprendizajes.TOPE_CHARS
    assert "APR-30:" in texto and "APR-1:" not in texto  # caben las más nuevas


def test_ajustes_ver_editar_pausar_y_borrar(cfg: Config, tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    crear_usuario(tmp_path / "auth.json", "ana", "contrasena-de-ejemplo")
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    app = crear_app(
        store,
        None,  # type: ignore[arg-type]
        Auth(tmp_path / "auth.json"),
        cfg.model_copy(update={"hosts": ["testserver"]}),
        static_dir=static,
        usuario="ana",
        registro=Registro([mazo_ext.extension(cfg)]),
    )
    c = TestClient(app, base_url="https://testserver")
    r = c.post("/login", json={"usuario": "ana", "password": "contrasena-de-ejemplo"})
    c.headers["x-csrf"] = r.json()["csrf"]
    assert c.get("/api/aprendizajes").json() == {"items": []}
    assert c.get("/ext/mazo/aprendizajes.js").status_code == 200
    aprendizajes.apuntar(store, "Responde corto", "web")

    ruta = "/api/aprendizajes/APR-1"
    cambio = {"if_version": 1, "texto": "Responde muy corto", "estado": "pausado"}
    (item,) = c.put(ruta, json=cambio).json()["items"]
    assert (item["texto"], item["estado"], item["proyecto_nombre"]) == (
        "Responde muy corto",
        "pausado",
        "web",
    )
    assert c.put(ruta, json=cambio).status_code == 409
    borrar = c.request("DELETE", ruta, json={"if_version": item["version"]})
    assert borrar.json() == {"items": []}


def test_un_mensaje_que_empieza_dictando_lleva_la_nota() -> None:
    for dicho in (
        "Nunca uses emojis.",
        "Por favor, a partir de ahora IVA incluido",
        "never do that",
    ):
        assert aprendizajes.pista(dicho) == aprendizajes.PISTA
    for otro in ("Arregla el test que nunca pasa", "¿Siempre tarda tanto?", "Neverland"):
        assert not aprendizajes.pista(otro)
