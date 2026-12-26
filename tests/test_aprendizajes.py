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
    regla = {"texto": "Responde corto", "proyecto": "web"}
    assert c.post("/api/aprendizajes", json=regla).status_code == 400  # sin su pregunta, no
    for tid, texto in (("W-1", "¿Revocamos el acceso?"), ("W-2", "¿El menú arriba?")):
        pregunta = {"to": "yo", "text": texto, "options": ["Sí", "No"]}
        store.set("tasks", tid, {"scope": "web", "title": "X", "question": pregunta}, None)
    assert c.post("/api/aprendizajes", json={**regla, "de": {"tarea": "W-1"}}).status_code == 400
    assert c.post("/api/aprendizajes", json={**regla, "de": {"tarea": "W-2"}}).status_code == 200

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

    # Con ámbito de otra app, Ajustes no lo llama «General»
    for i, scopes in ((2, ["web", "otra"]), (3, "web")):
        datos = {"texto": "De fuera", "estado": "activo", "scopes": scopes, "roles": ["*"]}
        store.set("aprendizajes", f"APR-{i}", datos, None)
    nombres = [x["proyecto_nombre"] for x in c.get("/api/aprendizajes").json()["items"]]
    assert nombres == ["No se usa aquí", "web, otra"]
    # «Esto no me lo preguntes» guarda la regla en su proyecto aunque otra app tenga la misma frase
    # para más
    nueva = {"texto": "De fuera", "proyecto": "web", "de": {"tarea": "W-2"}}
    assert c.post("/api/aprendizajes", json=nueva).status_code == 200
    doc = store.get("aprendizajes", "APR-4")
    assert doc and doc["data"]["proyecto"] == "web" and aprendizajes.ambito(doc["data"]) == ("web",)
    assert "APR-4" in str(aprendizajes.bloque(store, {"scope": "web"}))
    assert "APR-4" not in str(aprendizajes.bloque(store, {"scope": "otra"}))
    # De un proyecto que ya no está en la config: con su nombre, nunca como general
    ida = {"texto": "De una ida", "proyecto": "vieja", "de": {"tarea": "W-2"}}
    assert c.post("/api/aprendizajes", json=ida).status_code == 200
    doc = store.get("aprendizajes", "APR-5")
    assert doc and doc["data"]["proyecto"] == "vieja"
    assert "APR-5" not in str(aprendizajes.bloque(store, {"scope": "web"}))
    assert "APR-5" not in str(aprendizajes.bloque(store, {"scope": None}))
    for malo in ("   ", "p" * 101, 7):
        assert c.post("/api/aprendizajes", json={**ida, "proyecto": malo}).status_code == 400
    assert len(store.list("aprendizajes")) == 4


def test_un_mensaje_que_empieza_dictando_lleva_la_nota() -> None:
    for dicho in (
        "Nunca uses emojis.",
        "Por favor, a partir de ahora IVA incluido",
        "never do that",
    ):
        assert aprendizajes.pista(dicho) == aprendizajes.PISTA
    for otro in ("Arregla el test que nunca pasa", "¿Siempre tarda tanto?", "Neverland"):
        assert not aprendizajes.pista(otro)


def test_lo_de_otro_proyecto_o_con_un_ambito_que_no_entiende_no_sale_como_general(
    cfg: Config, tmp_path: Path
) -> None:
    """Otra app puede guardar en la misma colección con `scopes` y `roles` en vez de `proyecto`."""
    store = Store(tmp_path / "t.db")
    ambitos: list[dict[str, Any]] = [
        {"scopes": ["*"], "roles": ["*"]},
        {"scopes": ["web", "tercera"], "roles": ["*"]},
        {"scopes": ["otra"], "roles": ["*"]},
        {"scopes": ["*"], "roles": ["cto"]},
        {"scopes": "otra"},
        {"proyecto": "web", "scopes": ["otra"]},
    ]
    # Para otra app, sin roles es para todos
    assert all(
        aprendizajes.ambito({"scopes": ["*"], "roles": r}) is None for r in ([], None, ["*", "x"])
    )
    for i, ambito in enumerate(ambitos, start=1):
        datos = {"texto": f"Regla {i}", "estado": "activo", **ambito}
        store.set("aprendizajes", f"APR-{i}", datos, None)

    def salen(scope: str | None) -> list[str]:
        texto = aprendizajes.bloque(store, {"scope": scope}) or ""
        return [d["id"] for d in aprendizajes.listar(store) if f"- {d['id']}" in texto]

    assert salen("web") == ["APR-1", "APR-2"]
    assert salen("otra") == ["APR-1", "APR-3"]
    assert salen(None) == ["APR-1"]
    # Lo mismo dicho como general no se da por apuntado con el que solo vale para otro
    assert aprendizajes.apuntar(store, "Regla 3", None)["id"] == "APR-7"
    assert "- APR-7: Regla 3" in str(aprendizajes.bloque(store, {"scope": "web"}))
    # Corregirla diciendo dónde vale la deja valiendo ahí
    aprendizajes.apuntar(store, "Regla 3, mejor", "web", "APR-3")
    assert salen("web") == ["APR-1", "APR-2", "APR-3", "APR-7"]
    assert salen("otra") == ["APR-1", "APR-7"]


def test_corregir_uno_de_otra_app_no_lo_ensancha_ni_lo_deja_sin_usar(
    cfg: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "t.db")
    registro = Registro([mazo_ext.extension(cfg)])
    monkeypatch.setattr(mcp_bandeja, "_nucleo_cache", [Nucleo(store, cfg, registro=registro)])
    store.set("sessions", "s1", {"scope": "web"}, None)
    monkeypatch.setenv("BANDEJA_SESION", "s1")
    for i, scopes, roles in ((1, ["web", "otra"], ["*"]), (2, ["*"], ["cto"])):
        datos = {"texto": f"Regla {i}", "estado": "activo", "scopes": scopes, "roles": roles}
        store.set("aprendizajes", f"APR-{i}", datos, None)

    def corregir(apr: str, **mas: Any) -> str:
        args = {"texto": f"{apr} mejor", "sustituye": apr, **mas}
        res = aprendizajes.HERRAMIENTA_MCP.llamar(aprendizajes.HERRAMIENTA, args)
        assert res and not res.get("isError")
        return str(res["content"][0]["text"])

    def visto(scope: str | None) -> str:
        return aprendizajes.bloque(store, {"scope": scope}) or ""

    assert "- APR-1 (solo en: web, otra): Regla 1" in visto("web")
    assert "de los proyectos web, otra" in corregir("APR-1")
    assert "APR-1" in visto("otra") and "APR-1" not in visto(None)

    assert "(APR-2, general)" in corregir("APR-2")
    assert "- APR-2: APR-2 mejor" in visto(None)

    assert "Ya no se usa en: otra." in corregir("APR-1", proyecto="web")
    assert "APR-1" in visto("web") and "APR-1" not in visto("otra")


def test_corregir_uno_de_un_proyecto_sin_decirlo_no_lo_hace_general(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    aprendizajes.apuntar(store, "IVA aparte", "web")
    doc = aprendizajes.apuntar(store, "IVA incluido", None, "APR-1")
    assert doc["data"]["proyecto"] == "web"
    assert aprendizajes.bloque(store, {"scope": "otra"}) is None


@pytest.mark.parametrize(("ajeno", "general"), [(None, "todos"), ("todos", "*")])
def test_pidiendolo_un_aprendizaje_de_un_proyecto_pasa_a_general(
    cfg: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ajeno: str | None, general: str
) -> None:
    if ajeno:  # un proyecto que se llama como el valor: manda el proyecto
        cfg.scopes[ajeno] = cfg.scopes["web"]
    store = Store(tmp_path / "t.db")
    registro = Registro([mazo_ext.extension(cfg)])
    monkeypatch.setattr(mcp_bandeja, "_nucleo_cache", [Nucleo(store, cfg, registro=registro)])
    store.set("sessions", "s1", {"scope": "web"}, None)
    monkeypatch.setenv("BANDEJA_SESION", "s1")
    aprendizajes.apuntar(store, "IVA aparte", "web")
    de_otra_app = {"texto": "Regla", "estado": "activo", "scopes": ["web"], "roles": ["cto"]}
    store.set("aprendizajes", "APR-2", de_otra_app, None)

    herramienta = aprendizajes.HERRAMIENTA_MCP
    esquema = herramienta.definiciones[0]["inputSchema"]
    assert (
        f"con «{general}», que lo hace general" in esquema["properties"]["proyecto"]["description"]
    )
    for apr in ("APR-1", "APR-2"):
        args = {"texto": f"{apr} siempre", "sustituye": apr, "proyecto": general}
        res = herramienta.llamar(aprendizajes.HERRAMIENTA, args)
        assert res and f"({apr}, general)" in res["content"][0]["text"]
    assert "- APR-2: APR-2 siempre" in (aprendizajes.bloque(store, {"scope": "otra"}) or "")
    assert "- APR-1: APR-1 siempre" in (aprendizajes.bloque(store, {"scope": None}) or "")

    if ajeno:
        args = {"texto": "Solo ahí", "proyecto": ajeno}
        res = herramienta.llamar(aprendizajes.HERRAMIENTA, args)
        assert res and f"del proyecto {ajeno}" in res["content"][0]["text"]
