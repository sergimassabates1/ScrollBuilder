"""«Solo la carpeta del proyecto»: con qué se lanza `claude` y, a mano, qué cierra de verdad.

Aquí no se gasta suscripción. Lo que cierra de verdad, con una sesión real:
`uv run python tests/real_solo_carpeta.py`.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from test_automaticas import VIEJA, _mundo

from bandeja import automaticas, pausas, solo_carpeta
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.runner import Runner, argv_solo_carpeta
from bandeja.store import Store

PASS = "una-contraseña-larga"
FAKE = Path(__file__).parent / "fixtures" / "fake_claude.py"


def _cfg(base: Path) -> Config:
    return Config(data_dir=base / "datos", auth_path=base / "config" / "auth.json")


def _argv(cfg: Config, repo: Path, **kw: object) -> list[str]:
    return argv_solo_carpeta(
        session_id=str(uuid.uuid4()), resume=False, model="haiku", cfg=cfg, repo=repo, **kw
    )


def _valor(argv: list[str], opcion: str) -> str:
    return argv[argv.index(opcion) + 1]


def test_argv_sin_terminal_y_encerrado(tmp_path: Path) -> None:
    repo = tmp_path / "mi proyecto"
    repo.mkdir()
    argv = _argv(_cfg(tmp_path), repo)
    herramientas = _valor(argv, "--tools").split(",")
    assert not {"Bash", "Monitor", "PowerShell", "Agent", "Task", "Skill"} & set(herramientas)
    assert _valor(argv, "--permission-mode") == "dontAsk"
    assert _valor(argv, "--setting-sources") == ""
    assert "--strict-mcp-config" in argv and "--plugin-dir" not in argv
    ajustes = json.loads(_valor(argv, "--settings"))
    permisos = ajustes["permissions"]
    assert permisos["blockReadsOutsideWorkingDirectories"] is True
    assert permisos["blockWritesOutsideWorkingDirectories"] is True
    assert ajustes["disableAllHooks"] and ajustes["disableSkillShellExecution"]
    assert f"Edit(/{repo}/.git/**)" in permisos["deny"]
    assert [a for i, a in enumerate(argv) if argv[i - 1] == "--add-dir"] == [
        str(_cfg(tmp_path).adjuntos)
    ]
    mcp = json.loads(_valor(argv, "--mcp-config"))["mcpServers"]["bandeja"]["env"]
    assert mcp["BANDEJA_SOLO"] == "preguntar,mostrar,bloqueo_pc"
    assert json.loads(mcp["BANDEJA_VISUALES_RAICES"]) == [
        str(repo),
        str(_cfg(tmp_path).adjuntos),
    ]


def test_interruptor_y_carpeta_amplia(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    assert not solo_carpeta.activo(cfg)
    solo_carpeta.poner(cfg, True)
    assert solo_carpeta.activo(cfg)
    solo_carpeta.poner(cfg, False)
    assert not solo_carpeta.activo(cfg)
    assert solo_carpeta.carpeta_amplia(cfg, Path.home())
    assert solo_carpeta.carpeta_amplia(cfg, tmp_path)  # contiene los ajustes de la bandeja
    assert not solo_carpeta.carpeta_amplia(cfg, tmp_path / "proyecto")


def test_el_run_de_un_proyecto_va_encerrado_y_lo_automatico_no_corre(
    tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    log = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(log))
    cfg = Config.model_validate(
        {
            "proyectos": {"web": {"repo": str(repo), "name": "Web"}},
            "auth_path": str(tmp_path / "config" / "auth.json"),
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "runs_dir": str(tmp_path_factory.mktemp("estado") / "runs"),
            "run_timeout_s": 20,
        }
    )
    solo_carpeta.poner(cfg, True)
    store = Store(tmp_path / "t.db")
    runner = Runner(store, cfg, tmp_path, claude_bin=str(FAKE))

    async def correr(sid: str) -> dict:  # type: ignore[type-arg]
        return (await runner.wait(await runner.start(sid, "hola")))["data"]

    chat = runner.new_session("web", "Charla", None, "web-cos")
    assert asyncio.run(correr(chat))["status"] == "done"
    argv = json.loads(log.read_text().splitlines()[0])["argv"]
    assert "Bash" not in _valor(argv, "--tools").split(",")
    assert _valor(argv, "--setting-sources") == ""

    auto = runner.new_session("web", "Tick", None, "web-cos")
    doc = store.get("sessions", auto)
    assert doc is not None
    store.update("sessions", auto, {"auto": True}, if_version=doc["version"])
    run = asyncio.run(correr(auto))
    assert run["status"] == "failed" and "tareas automáticas no corren" in run["error"]
    assert len(log.read_text().splitlines()) == 1  # ni se lanzó `claude`


def test_api_pide_sesion_y_csrf(tmp_path: Path) -> None:
    cfg = Config.model_validate({"auth_path": str(tmp_path / "config" / "auth.json")})
    crear_usuario(cfg.auth_path, "ana", PASS)
    static = tmp_path / "web"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    app = crear_app(Store(tmp_path / "t.db"), None, Auth(cfg.auth_path), cfg, static_dir=static)  # type: ignore[arg-type]
    c = TestClient(app, base_url="https://127.0.0.1")
    assert c.get("/api/solo-carpeta").status_code == 401
    csrf = c.post("/login", json={"usuario": "ana", "password": PASS}).json()["csrf"]
    assert c.put("/api/solo-carpeta", json={"activo": True}).status_code == 403
    assert not solo_carpeta.activo(cfg)
    r = c.put("/api/solo-carpeta", json={"activo": True}, headers={"x-csrf": csrf})
    assert r.json() == {"activo": True} and solo_carpeta.activo(cfg)


def test_el_lanzador_no_arranca_ni_gasta_intentos_y_dice_por_que(tmp_path: Path) -> None:
    """Antes, cada tarea lista se lanzaba 10 veces, fallaba y acababa en una pregunta."""
    m = _mundo(tmp_path)
    m.nucleo.cfg.auth_path = tmp_path / "config" / "auth.json"  # la marca, solo de este test
    solo_carpeta.poner(m.nucleo.cfg, True)
    m.encender("web", a_la_vez=3)
    m.tarea("T-1")
    m.tarea("T-2", status="running", lane={"by": "web", "beatAt": VIEJA, "entregada": VIEJA})
    for _ in range(15):
        m.pasada(11)
    assert not m.store.list("sessions") and not m.store.list("runs")
    assert m.datos("T-1")["status"] == "frontier" and "question" not in m.datos("T-1")
    d = automaticas.resumen(m.nucleo, m.ahora)
    assert d["parado"] == "solo_carpeta"
    assert "Solo la carpeta del proyecto" in str(automaticas.frase_de_parada(d))
    ficha = automaticas.ficha(m.store, m.nucleo.cfg, "T-1", m.ahora)
    assert "Solo la carpeta del proyecto" in ficha["espera"]

    solo_carpeta.poner(m.nucleo.cfg, False)
    m.pasada()
    assert m.sesiones("task") == ["T-1"] and m.sesiones("review") == ["T-2"]


def test_no_se_reanuda_una_pausa_mientras_este_encendido(tmp_path: Path) -> None:
    m = _mundo(tmp_path)
    m.nucleo.cfg.auth_path = tmp_path / "config" / "auth.json"
    m.encender("web")
    m.tarea("T-1")
    m.pasada()
    asyncio.run(automaticas.pausar(m.nucleo, "T-1", m.ahora))
    solo_carpeta.poner(m.nucleo.cfg, True)
    runs = len(m.store.list("runs"))
    with pytest.raises(ValueError, match="Solo la carpeta"):
        asyncio.run(automaticas.reanudar(m.nucleo, "T-1", m.ahora))
    for _ in range(3):
        m.pasada(11)
    assert m.store.get(pausas.COLECCION, "T-1") is not None
    assert len(m.store.list("runs")) == runs

    # El «encender» tras un apagado total tampoco las reanuda
    m.runner.cfg = m.nucleo.cfg  # type: ignore[attr-defined]
    asyncio.run(automaticas.apagar(m.nucleo, "total", m.ahora))
    hecho = asyncio.run(automaticas.apagar(m.nucleo, "encendido", m.ahora))
    assert not hecho["reanudadas"] and len(m.store.list("runs")) == runs
