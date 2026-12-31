import asyncio
import itertools
import json
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja import hilo, i18n
from bandeja.bandeja import items, preguntas_chat
from bandeja.bases import VIDA_S, Bases
from bandeja.config import Config, nombre_efectiva
from bandeja.extensiones import Extension, PaqueteClaude, Registro
from bandeja.runner import (
    NO_INSTALADO,
    REGLA_INGLES,
    SIN_SESION,
    SKILLS_PLUGIN,
    Runner,
    Uso,
    agente_para,
    agente_vigente,
    argv_claude,
    argv_ligera,
    fallo_de_instalacion,
)
from bandeja.store import Doc, Store

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")


@pytest.fixture
def cfg(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> Config:
    repo = tmp_path / "repo"
    repo.mkdir()
    plugin = tmp_path / "plugin"
    (plugin / "agents").mkdir(parents=True)
    (plugin / "agents" / "cto.md").write_text("x")
    (plugin / ".claude-plugin").mkdir()
    (plugin / ".claude-plugin" / "plugin.json").write_text('{"name": "mi-plugin"}')
    return Config.model_validate(
        {
            "plugin_dir": str(plugin),
            "proyectos": {"web": {"repo": str(repo), "name": "Mi web"}},
            "run_timeout_s": 5,
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "runs_dir": str(tmp_path_factory.mktemp("estado") / "runs"),
        }
    )


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


@pytest.fixture
def argv_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    log = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(log))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-no")
    return log


def _llamadas(log: Path) -> list[dict]:  # type: ignore[type-arg]
    return [json.loads(x) for x in log.read_text().splitlines()]


def _argv(cfg: Config, tmp_path: Path, *, resume: bool) -> list[str]:
    return argv_claude(
        session_id="s-1",
        resume=resume,
        model="sonnet",
        agent=None,
        cfg=cfg,
        data=tmp_path,
        repo=cfg.scope("web").repo,
    )


def test_argv_primera_vez_session_id(cfg: Config, tmp_path: Path) -> None:
    argv = _argv(cfg, tmp_path, resume=False)
    assert argv[:2] == ["claude", "-p"]
    assert argv[argv.index("--session-id") + 1] == "s-1"
    assert "--resume" not in argv
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert "--include-partial-messages" in argv


def test_argv_despues_resume(cfg: Config, tmp_path: Path) -> None:
    argv = _argv(cfg, tmp_path, resume=True)
    assert argv[argv.index("--resume") + 1] == "s-1"
    assert "--session-id" not in argv


def test_argv_sin_bypass(cfg: Config, tmp_path: Path) -> None:
    for resume in (False, True):
        argv = _argv(cfg, tmp_path, resume=resume)
        flags = [a for a in argv if a.startswith("-")]
        assert not any("bypass" in a or "dangerously" in a for a in flags)
        assert argv[argv.index("--permission-mode") + 1] == "auto"
        assert "Bash(uv run pytest *)" in _permitidas(argv)
    assert "Bash(uv run *)" not in _permitidas(argv)


def _permitidas(argv: list[str]) -> list[str]:
    ajustes = json.loads(argv[argv.index("--settings") + 1])
    return ajustes["permissions"]["allow"]  # type: ignore[no-any-return]


def test_argv_reglas_con_espacios_intactas(cfg: Config, tmp_path: Path) -> None:
    # `--allowedTools` parte cada elemento por espacios: «Mi Carpeta» rompía la regla
    # de Edit y el chat no podía tocar src/. Las reglas van en `--settings` (JSON).
    repo = tmp_path / "Mi Carpeta"
    repo.mkdir()
    argv = argv_claude(
        session_id="s-1",
        resume=False,
        model="sonnet",
        agent=None,
        cfg=cfg,
        data=tmp_path,
        repo=repo,
    )
    assert "--allowedTools" not in argv
    assert f"Edit(/{repo}/**)" in _permitidas(argv)
    # `Edit(...)` ya cubre a Write; una regla `Write(...)` no casa
    assert f"Write(/{repo}/**)" not in _permitidas(argv)


def test_en_ingles_el_system_prompt_pide_ingles_y_en_espanol_no_cambia(
    cfg: Config, tmp_path: Path
) -> None:
    def prompts() -> list[str]:
        ligera = argv_ligera(session_id="s-1", resume=False, model="sonnet", cfg=cfg)
        con_proyecto = _argv(cfg, tmp_path, resume=False)
        return [
            con_proyecto[con_proyecto.index("--append-system-prompt") + 1],
            ligera[ligera.index("--system-prompt") + 1],
        ]

    es = prompts()
    i18n.fijar("en")  # `conftest` vuelve a dejarlo en español
    assert prompts() == [f"{p}\n\n{REGLA_INGLES}" for p in es]
    i18n.fijar("es")
    assert prompts() == es


def test_argv_modo_de_permisos_configurable(cfg: Config, tmp_path: Path) -> None:
    cfg.permission_mode = "dontAsk"
    argv = _argv(cfg, tmp_path, resume=False)
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"


def test_con_proyecto_la_memoria_y_las_preguntas_en_texto_siguen(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_DISABLE_AUTO_MEMORY", raising=False)
    monkeypatch.setenv("FAKE_CLAUDE_FINAL", "¿Quieres que te lo cuente con más detalle?")
    runner = Runner(store, cfg, tmp_path, claude_bin=str(FAKE))
    sid = runner.new_session("web", "Normal", None, "web-cos")
    assert asyncio.run(_correr(runner, sid))["status"] == "done"
    assert _llamadas(argv_log)[0]["env"]["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] is None
    assert store.get("sessions", sid)["data"].get("preguntaPendiente")  # type: ignore[index]


def test_argv_sin_proyecto_no_carga_nada_ni_toca_el_equipo(cfg: Config) -> None:
    """Lo que hace barata y segura la conversación sin proyecto: si una de estas opciones se cae,
    vuelve a cargar el harness (35.000 tokens) o puede leer ficheros del equipo."""
    argv = argv_ligera(session_id="s-1", resume=True, model="sonnet", cfg=cfg)
    assert argv[argv.index("--resume") + 1] == "s-1"
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in argv and "--mcp-config" not in argv
    assert "--plugin-dir" not in argv and "--append-system-prompt" not in argv
    assert argv[argv.index("--tools") + 1] == "WebSearch,WebFetch,Read"
    assert argv[argv.index("--allowedTools") + 1] == "WebSearch,WebFetch"
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert [argv[i + 1] for i, a in enumerate(argv) if a == "--add-dir"] == [str(cfg.adjuntos)]


def test_sesion_sin_proyecto_corre_ligera_y_se_reanuda(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_FINAL", "¿Quieres que te lo cuente con más detalle?")
    runner = Runner(store, cfg, tmp_path, claude_bin=str(FAKE))
    sid = runner.new_session("", "Suelta", None, "")
    datos = store.get("sessions", sid)["data"]  # type: ignore[index]
    assert datos["agent"] is None and datos["cwd"] == str(cfg.dir_sin_proyecto)

    async def dos() -> list[str]:
        return [(await _correr(runner, sid, t))["status"] for t in ("hola", "otra")]

    assert asyncio.run(dos()) == ["done", "done"]
    llamadas = _llamadas(argv_log)
    primera, segunda = (x["argv"] for x in llamadas)
    # `--setting-sources ""` no apaga la memoria automática: lo hace el entorno.
    assert all(x["env"]["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1" for x in llamadas)
    # Lo que pregunta un chat suelto no sube al Mazo.
    assert not store.get("sessions", sid)["data"].get("preguntaPendiente")  # type: ignore[index]
    assert "--session-id" in primera and "--resume" in segunda
    assert all("--plugin-dir" not in a and "--strict-mcp-config" in a for a in (primera, segunda))


def test_las_skills_de_los_plugins_van_en_los_chats_y_no_en_lo_automatico(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    registro = Registro(
        [Extension(nombre="x", skills=lambda: [PaqueteClaude(tmp_path / "sk", [("p-x:y", "z")])])]
    )
    runner = Runner(store, cfg, tmp_path, claude_bin=str(FAKE), registro=registro)
    chat = runner.new_session("web", "Chat", None, "web-cos")
    auto = runner.new_session("web", "Tick", None, "web-cos")
    doc = store.get("sessions", auto)
    assert doc is not None
    store.set("sessions", auto, {**doc["data"], "auto": True}, doc["version"])
    for sid in (chat, auto):
        assert asyncio.run(_correr(runner, sid))["status"] == "done"
    con, sin = (x["argv"] for x in _llamadas(argv_log))
    assert str(tmp_path / "sk") in con and str(tmp_path / "sk") not in sin


def test_agente_para(cfg: Config) -> None:
    assert agente_para(cfg, "web-cto") == "mi-plugin:cto"
    assert agente_para(cfg, "web-cos") is None
    assert agente_para(cfg, "yo") is None


async def _correr(runner: Runner, sid: str, prompt: str = "hola") -> dict:  # type: ignore[type-arg]
    rid = await runner.start(sid, prompt)
    return (await runner.wait(rid))["data"]


def test_run_guarda_tokens_y_segundos(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web-cos")
    run = asyncio.run(_correr(runner, sid))
    assert run["status"] == "done"
    assert run["result"] == "Hola"
    assert run["tokens"] == {
        "claude-sonnet-5-5": {"input": 10, "output": 20, "cacheRead": 30, "cacheWrite": 40}
    }
    assert run["seconds"] >= 0
    assert store.get("sessions", sid)["data"]["started"] is True  # type: ignore[index]
    llamada = _llamadas(argv_log)[0]
    assert llamada["cwd"] == str(cfg.scope("web").repo)
    assert llamada["env"]["BANDEJA_DATA_DIR"] == str(tmp_path)
    assert llamada["env"]["BANDEJA_SESSION"] == sid  # quien reclama desde dentro sabe de quién es
    assert llamada["argv"][llamada["argv"].index("--model") + 1] == "opus"  # «conversación»


def test_el_run_sabe_donde_esta_la_config_con_las_extensiones(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    """`bandeja tablero` dentro del run lee de ahí qué colecciones cierran las extensiones: sin esa
    variable no vería ninguna y dejaría abierto lo que está cerrado."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    asyncio.run(_correr(runner, sid))
    ruta = _llamadas(argv_log)[0]["env"]["BANDEJA_CONFIG"]
    assert ruta and Path(ruta).is_file()


@pytest.mark.parametrize(("quitar", "llega"), [(False, "sk-no"), (True, None)])
def test_env_respeta_la_clave_del_usuario(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, quitar: bool, llega: str | None
) -> None:
    cfg = cfg.model_copy(update={"quitar_claves_api": quitar})
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    asyncio.run(_correr(runner, sid))
    assert _llamadas(argv_log)[0]["env"]["ANTHROPIC_API_KEY"] == llega


def test_env_lleva_el_scope_de_la_sesion(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Los hooks saben de qué proyecto es el run y le dan sus aprendizajes."""
    monkeypatch.setenv("BANDEJA_SCOPE", "otro")  # el del núcleo no se cuela
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    asyncio.run(_correr(runner, sid))
    assert _llamadas(argv_log)[0]["env"]["BANDEJA_SCOPE"] == "web"


def test_chat_con_la_carpeta_movida_sigue_en_la_de_su_proyecto(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    """Si falla, mover la carpeta de un proyecto deja sin poder seguir sus chats."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    viejo = {"cwd": str(tmp_path / "ya-no-esta"), "started": True}
    store.update("sessions", sid, viejo, store.get("sessions", sid)["version"])

    assert asyncio.run(_correr(runner, sid))["status"] == "done"

    (llamada,) = _llamadas(argv_log)
    assert llamada["cwd"] == str(cfg.scope("web").repo)
    assert "--resume" in llamada["argv"]
    assert store.get("sessions", sid)["data"]["cwd"] == str(cfg.scope("web").repo)


@pytest.mark.parametrize("quitado", [False, True])
def test_chat_no_se_muda_si_falta_su_proyecto_o_esta_quitado(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, quitado: bool
) -> None:
    """Si falla, un disco sin montar deja el chat para siempre en «sin proyecto» y sin avisar."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    repo = cfg.scope("web").repo
    cwd = str(tmp_path / "ya-no-esta") if quitado else str(repo)
    viejo = {"cwd": cwd, "started": True}
    store.update("sessions", sid, viejo, store.get("sessions", sid)["version"])
    if not quitado:
        repo.rename(tmp_path / "desmontado")

    async def mandar() -> None:
        rid = await runner.start(sid, "hola")
        if quitado:  # se quita con el mensaje ya aceptado
            cfg.quitados = frozenset({"web"})
        await runner.wait(rid)

    asyncio.run(mandar())

    assert store.get("sessions", sid)["data"]["cwd"] == cwd
    if not quitado:
        (tmp_path / "desmontado").rename(repo)
        assert asyncio.run(_correr(runner, sid))["status"] == "done"
        assert _llamadas(argv_log)[-1]["cwd"] == str(repo)


def test_segunda_vez_resume(cfg: Config, store: Store, tmp_path: Path, argv_log: Path) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def dos() -> None:
        await _correr(runner, sid)
        await _correr(runner, sid)

    asyncio.run(dos())
    a, b = _llamadas(argv_log)
    assert "--session-id" in a["argv"]
    assert "--resume" in b["argv"]


def test_cola_por_sesion(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "0.3")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def dos() -> tuple[dict, dict]:  # type: ignore[type-arg]
        r1 = await runner.start(sid, "uno")
        r2 = await runner.start(sid, "dos")
        assert store.get("runs", r2)["data"]["status"] == "queued"  # type: ignore[index]
        return (await runner.wait(r1))["data"], (await runner.wait(r2))["data"]

    d1, d2 = asyncio.run(dos())
    assert d2["startedAt"] >= d1["endedAt"]


def test_run_fallido(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_FAIL", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(_correr(runner, sid))
    assert run["status"] == "failed"
    assert run["permissionDenials"] == [{"tool_name": "WebFetch"}]


def test_claude_no_encontrado(cfg: Config, store: Store, tmp_path: Path) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin="/no/existe/claude")
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(_correr(runner, sid))
    assert run["status"] == "failed"
    assert run["error"] == "Claude Code no está instalado o no tiene sesión iniciada en el PC"


def test_tiempo_agotado(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_HANG", "1")
    cfg.run_timeout_s = 1
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(_correr(runner, sid))
    assert run["status"] == "failed"
    assert run["error"] == "tiempo agotado"


def test_la_sesion_guarda_su_ultimo_run(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # La lista de conversaciones avisa de las que terminaron sin cargar los runs.
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def uno(prompt: str) -> str:
        rid = await runner.start(sid, prompt)
        await runner.wait(rid)
        return rid

    rid = asyncio.run(uno("hola"))
    run = store.get("runs", rid)["data"]  # type: ignore[index]
    ultimo = store.get("sessions", sid)["data"]["lastRun"]  # type: ignore[index]
    assert ultimo == {"id": rid, "status": "done", "endedAt": run["endedAt"]}
    monkeypatch.setenv("FAKE_CLAUDE_FAIL", "1")
    rid2 = asyncio.run(uno("otra"))
    ultimo = store.get("sessions", sid)["data"]["lastRun"]  # type: ignore[index]
    assert (ultimo["id"], ultimo["status"]) == (rid2, "failed")


def test_si_falla_el_aviso_el_run_sigue(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    original = runner._actualizar

    def falla(coll: str, doc_id: str, cambios: dict) -> dict:  # type: ignore[type-arg]
        if "lastRun" in cambios:
            raise RuntimeError("base bloqueada")
        return original(coll, doc_id, cambios)  # type: ignore[return-value]

    monkeypatch.setattr(runner, "_actualizar", falla)
    assert asyncio.run(_correr(runner, sid))["status"] == "done"
    assert "lastRun" not in store.get("sessions", sid)["data"]  # type: ignore[index]


def test_recuperar_runs_huerfanos(cfg: Config, store: Store, tmp_path: Path) -> None:
    store.set("runs", "r1", {"session": "s", "status": "running"}, None)
    store.set("runs", "r2", {"session": "s", "status": "queued"}, None)
    store.set("runs", "r3", {"session": "s", "status": "done"}, None)
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    assert asyncio.run(runner.recover())["fallidos"] == 2  # sin pid ni log, y sin sesión
    r1 = store.get("runs", "r1")["data"]  # type: ignore[index]
    assert (r1["status"], r1["error"]) == ("failed", "reinicio del núcleo")
    assert store.get("runs", "r3")["data"]["status"] == "done"  # type: ignore[index]


def test_recuperar_marca_la_sesion(cfg: Config, store: Store, tmp_path: Path) -> None:
    store.set("sessions", "s", {"lastRun": {"id": "r1", "status": "running"}}, None)
    store.set("runs", "r1", {"session": "s", "status": "running"}, None)
    store.set("runs", "r2", {"session": "sin-sesion", "status": "queued"}, None)
    asyncio.run(Runner(store, cfg, tmp_path, claude_bin=FAKE).recover())
    ultimo = store.get("sessions", "s")["data"]["lastRun"]  # type: ignore[index]
    assert (ultimo["id"], ultimo["status"]) == ("r1", "failed")
    assert ultimo["endedAt"]


def test_subscribe_recibe_texto_y_herramienta(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "0.2")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def escuchar() -> list[dict]:  # type: ignore[type-arg]
        eventos: list[dict] = []  # type: ignore[type-arg]

        async def lector() -> None:
            async for ev in runner.subscribe(sid):
                eventos.append(ev)
                if ev["type"] in ("done", "error"):
                    return

        tarea = asyncio.create_task(lector())
        await asyncio.sleep(0)
        await runner.start(sid, "hola")
        await asyncio.wait_for(tarea, 5)
        return eventos

    eventos = asyncio.run(escuchar())
    tipos = [e["type"] for e in eventos]
    assert tipos[0] == "start"
    assert {"type": "text", "delta": "Hola "} in eventos
    assert {
        "type": "tool",
        "id": "toolu_1",
        "name": "Bash",
        "summary": "bandeja tablero get",
        "input": "bandeja tablero get",
        "parent": None,
    } in eventos
    assert {
        "type": "tool_result",
        "id": "toolu_1",
        "output": "T-1 frontier",
        "isError": False,
    } in eventos
    # Lo que hace un subagente va colgado de su herramienta, y su texto no se mezcla con el hilo.
    sub = next(e for e in eventos if e["type"] == "tool" and e["id"] == "toolu_2")
    assert sub["parent"] == "toolu_1"
    assert {"type": "text", "delta": "texto del subagente"} not in eventos
    assert tipos.index("tool") < tipos.index("tool_result")
    assert tipos[-1] == "done"


def test_run_guarda_los_pasos_para_el_historial(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(_correr(runner, sid))
    pasos = run["steps"]
    assert [p["type"] for p in pasos] == ["text", "tool", "tool", "text"]
    assert pasos[0] == {"type": "text", "text": "Hola "}
    assert pasos[1]["name"] == "Bash"
    assert pasos[1]["output"] == "T-1 frontier"
    assert pasos[1]["isError"] is False
    assert pasos[2]["parent"] == "toolu_1"
    assert pasos[3] == {"type": "text", "text": "Mundo"}


def test_prompt_va_por_stdin_y_no_en_argv(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    asyncio.run(_correr(runner, sid, "--dangerously-skip-permissions"))
    llamada = _llamadas(argv_log)[0]
    assert "--dangerously-skip-permissions" not in llamada["argv"]
    assert llamada["stdin"] == "--dangerously-skip-permissions"


def test_argv_no_lleva_el_prompt(cfg: Config, tmp_path: Path) -> None:
    argv = _argv(cfg, tmp_path, resume=False)
    assert "hola" not in argv
    assert argv[:2] == ["claude", "-p"]


@pytest.mark.parametrize("resume", [False, True])
def test_argv_lleva_la_regla_de_la_rama(cfg: Config, tmp_path: Path, resume: bool) -> None:
    """Cada conversación en su rama y worktree: texto fijo del servidor, también al retomar."""
    import bandeja.runner as mod

    repo = cfg.scope("web").repo
    for orden in (["init", "-q"], ["remote", "add", "origin", "https://example.com/r.git"]):
        subprocess.run(["git", "-C", str(repo), *orden], check=True)
    argv = _argv(cfg, tmp_path, resume=resume)
    assert argv.count("--append-system-prompt") == 1
    regla = argv[argv.index("--append-system-prompt") + 1]
    assert regla.startswith(mod.REGLA_RAMA)
    assert "git worktree add ../_worktrees/<rama> -b <rama> origin/main" in regla
    assert "carpeta principal" in regla
    assert mod.REGLA_ENTREGA in regla  # y llevar el cambio hasta el final, como los otros motores
    assert "nunca" in regla.lower()
    assert "segundo plano" in regla  # La espera a las tareas de fondo tiene tope
    assert mod.REGLA_SEGUNDO_PLANO.split("{")[0] in regla


def _settings(argv: list[str]) -> dict[str, Any]:
    return json.loads(argv[argv.index("--settings") + 1])


def test_los_ajustes_de_claude_de_la_config_van_en_cada_run(cfg: Config, tmp_path: Path) -> None:
    """`claude_settings`: los recortes de contexto valen en todos los proyectos, y sus permisos solo
    pueden denegar más, nunca permitir."""
    fichero = tmp_path / "settings.json"
    fichero.write_text(
        json.dumps(
            {
                "permissions": {"allow": ["Bash(*)"], "deny": ["Workflow"]},
                "disableClaudeAiConnectors": True,
                "skillOverrides": {"docx": "name-only"},
                "hooks": {"PreToolUse": []},
                "env": {"X": "1"},
            }
        )
    )
    antes = _settings(_argv(cfg, tmp_path, resume=False))
    con = cfg.model_copy(update={"claude_settings": fichero})
    ahora = _settings(_argv(con, tmp_path, resume=False))
    assert set(antes) == {"permissions", "hooks"}  # `hooks`: las guardas de git propias
    assert set(ahora) == {*antes, "disableClaudeAiConnectors", "skillOverrides"}
    assert ahora["hooks"] == antes["hooks"]  # los del fichero no entran
    assert ahora["disableClaudeAiConnectors"] is True
    assert ahora["skillOverrides"] == {"docx": "name-only"}
    assert ahora["permissions"]["allow"] == antes["permissions"]["allow"]
    assert ahora["permissions"]["deny"] == [*antes["permissions"]["deny"], "Workflow"]


@pytest.mark.parametrize("texto", [None, "no es json", "[1]", '{"permissions": {"deny": 3}}'])
def test_unos_ajustes_de_claude_ilegibles_no_paran_el_run(
    cfg: Config, tmp_path: Path, texto: str | None
) -> None:
    fichero = tmp_path / "settings.json"
    if texto is not None:
        fichero.write_text(texto)
    con = cfg.model_copy(update={"claude_settings": fichero})
    assert _settings(_argv(con, tmp_path, resume=False)) == _settings(
        _argv(cfg, tmp_path, resume=False)
    )


def test_argv_ofrece_las_preguntas_con_botones(cfg: Config, tmp_path: Path) -> None:
    """Servidor MCP `bandeja`, su herramienta permitida y AskUserQuestion denegada."""
    for resume in (False, True):
        argv = _argv(cfg, tmp_path, resume=resume)
        config = json.loads(argv[argv.index("--mcp-config") + 1])
        ((nombre, servidor),) = config["mcpServers"].items()
        assert nombre == "bandeja"  # de ahí sale el nombre de la herramienta
        assert servidor["args"] == ["-P", "-m", "bandeja.mcp_bandeja"]
        assert Path(servidor["command"]).is_file()
        assert (Path(servidor["env"]["PYTHONPATH"]) / "bandeja" / "mcp_bandeja.py").is_file()
        assert "mcp__bandeja__preguntar" in _permitidas(argv)
        assert argv[argv.index("--disallowedTools") + 1] == "AskUserQuestion"
        regla = argv[argv.index("--append-system-prompt") + 1]
        assert "mcp__bandeja__preguntar" in regla and "termina el turno" in regla


def test_argv_ofrece_los_visuales(cfg: Config, tmp_path: Path) -> None:
    """Regla en cada run, herramienta permitida y el servidor MCP sabe dónde guardar y de
    qué carpetas puede copiar."""
    import bandeja.runner as mod

    for resume in (False, True):
        argv = _argv(cfg, tmp_path, resume=resume)
        assert "mcp__bandeja__mostrar" in _permitidas(argv)
        regla = argv[argv.index("--append-system-prompt") + 1]
        assert mod.REGLA_VISUALES in regla
        for texto in ("mcp__bandeja__mostrar", "captura", "HTML", "ruta", "subagente"):
            assert texto in mod.REGLA_VISUALES, texto
        servidor = json.loads(argv[argv.index("--mcp-config") + 1])["mcpServers"]["bandeja"]
        assert servidor["env"]["BANDEJA_VISUALES_DIR"] == str(cfg.visuales_dir)
        raices = json.loads(servidor["env"]["BANDEJA_VISUALES_RAICES"])
        assert str(cfg.scope("web").repo) in raices and "/tmp" in raices
        # `imaginar` y las integraciones son de una extensión: el núcleo no las anuncia. Sí pasa
        # la conversación que llama, para las notas que Claude pide.
        assert set(servidor["env"]) == {
            "PYTHONPATH",
            "BANDEJA_VISUALES_DIR",
            "BANDEJA_VISUALES_RAICES",
            "BANDEJA_SESION",
        }
        assert servidor["env"]["BANDEJA_SESION"] == "s-1"
        assert "mcp__bandeja__imaginar" not in _permitidas(argv)
        assert "mcp__bandeja__imaginar" not in regla


def test_argv_preguntas_con_rutas_con_espacios(
    cfg: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # El código puede estar en una carpeta con espacios y tildes («Mi Carpeta»): la
    # config va en un solo elemento del argv (JSON) y el permiso, igual, sin partirse.
    import bandeja.runner as mod

    raiz = tmp_path / "Mi Carpeta" / "src" / "bandeja"
    raiz.mkdir(parents=True)
    monkeypatch.setattr(mod, "__file__", str(raiz / "runner.py"))
    monkeypatch.setattr(mod.sys, "executable", str(tmp_path / "mi venv" / "bin" / "python"))
    argv = _argv(cfg, tmp_path, resume=False)
    assert argv.count("--mcp-config") == 1
    config = json.loads(argv[argv.index("--mcp-config") + 1])
    servidor = config["mcpServers"]["bandeja"]
    assert servidor["command"] == str(tmp_path / "mi venv" / "bin" / "python")
    assert servidor["env"]["PYTHONPATH"] == str(tmp_path / "Mi Carpeta" / "src")
    assert "mcp__bandeja__preguntar" in _permitidas(argv)
    assert argv[argv.index("--disallowedTools") + 1] == "AskUserQuestion"


def test_linea_que_no_es_objeto_no_cuelga(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_BADLINE", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(asyncio.wait_for(_correr(runner, sid), 10))
    assert run["status"] == "done"


def test_excepcion_inesperada_marca_failed(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    def roto(*_a: object, **_k: object) -> None:
        raise RuntimeError("fallo raro")

    import bandeja.runner as mod

    monkeypatch.setattr(mod.Pasos, "texto", roto)
    run = asyncio.run(asyncio.wait_for(_correr(runner, sid), 10))
    assert run["status"] == "failed"
    assert "fallo raro" in run["error"]


def test_tiempo_agotado_mata_tambien_a_los_hijos(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time

    monkeypatch.setenv("FAKE_CLAUDE_CHILD", "1")
    cfg.run_timeout_s = 1
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    t0 = time.monotonic()
    run = asyncio.run(asyncio.wait_for(_correr(runner, sid), 20))
    assert run["status"] == "failed"
    assert run["error"] == "tiempo agotado"
    assert time.monotonic() - t0 < 15


def test_sin_login_mensaje_legible(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_NOLOGIN", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(_correr(runner, sid))
    assert run["error"] == "Claude Code no está instalado o no tiene sesión iniciada en el PC"


def test_sin_proyecto_y_sin_sesion_dice_que_hacer_sin_dar_mas_permisos(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Una clave de API en la configuración de Claude Code no llega a un chat sin proyecto."""
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    monkeypatch.setenv("FAKE_CLAUDE_NOLOGIN", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("", "x", None, "web-cto")
    run = asyncio.run(_correr(runner, sid))
    assert run["error"].startswith(NO_INSTALADO) and "ANTHROPIC_API_KEY" in run["error"]
    assert fallo_de_instalacion(run) == SIN_SESION
    argv = json.loads(argv_log.read_text().splitlines()[-1])["argv"]
    assert argv[argv.index("--setting-sources") + 1] == ""


def test_display_se_guarda(cfg: Config, store: Store, tmp_path: Path, argv_log: Path) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def uno() -> dict:  # type: ignore[type-arg]
        rid = await runner.start(sid, "prompt interno largo", display="Respuesta: A")
        return (await runner.wait(rid))["data"]

    run = asyncio.run(uno())
    assert run["display"] == "Respuesta: A"
    assert run["prompt"] == "prompt interno largo"


def test_subscribe_tarde_recibe_lo_ya_emitido(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "0.5")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def tarde() -> list[dict]:  # type: ignore[type-arg]
        await runner.start(sid, "hola")
        await asyncio.sleep(0.3)  # el texto ya salió; el run sigue
        eventos: list[dict] = []  # type: ignore[type-arg]
        async for ev in runner.subscribe(sid):
            eventos.append(ev)
            if ev["type"] == "done":
                break
        return eventos

    eventos = asyncio.run(tarde())
    assert eventos[0]["type"] == "start"
    assert {"type": "text", "delta": "Hola "} in eventos
    assert eventos[-1]["type"] == "done"


def test_resultado_emitido_y_salida_lenta_es_done(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import bandeja.runner as mod

    monkeypatch.setattr(mod, "ESPERA_MUERTE_S", 0.5)
    monkeypatch.setenv("FAKE_CLAUDE_SLOW_EXIT", "3")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(asyncio.wait_for(_correr(runner, sid), 15))
    assert run["status"] == "done"
    assert run["result"] == "Hola"


def test_sin_login_conserva_el_error_original(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_NOLOGIN", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(_correr(runner, sid))
    assert run["error"].startswith(
        "Claude Code no está instalado o no tiene sesión iniciada en el PC"
    )
    assert "Not logged in" in run["errorOriginal"]


def test_resultado_emitido_y_cuelgue_sin_cerrar_salida_es_done(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time

    import bandeja.runner as mod

    monkeypatch.setattr(mod, "ESPERA_MUERTE_S", 0.5)
    monkeypatch.setenv("FAKE_CLAUDE_RESULT_HANG", "1")
    cfg.run_timeout_s = 30
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    t0 = time.monotonic()
    run = asyncio.run(asyncio.wait_for(_correr(runner, sid), 20))
    assert run["status"] == "done"
    assert run["result"] == "Hola"
    assert time.monotonic() - t0 < 10


def test_en_curso_acotado(cfg: Config, store: Store, tmp_path: Path) -> None:
    """Lo que se repite a quien entra tarde no crece sin límite durante un run largo."""
    import bandeja.runner as mod

    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    runner._publicar("s", {"type": "start", "run": "r"})
    for _ in range(5000):
        runner._publicar("s", {"type": "text", "delta": "ab"})
    assert runner._en_curso["s"] == [
        {"type": "start", "run": "r"},
        {"type": "text", "delta": "ab" * 5000},
    ]
    for i in range(mod.EN_CURSO_MAX + 50):
        runner._publicar("s", {"type": "tool", "id": str(i), "name": "Bash"})
    assert len(runner._en_curso["s"]) <= mod.EN_CURSO_MAX + 1
    assert "recortado" in runner._en_curso["s"][-1].get("delta", "")


def test_adjuntos_van_al_stdin_con_su_ruta_y_el_run_sin_ella(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    ruta = str(cfg.adjuntos_dir / "ab.png")
    adj = {"id": "ab", "nombre": "foto.png", "tipo": "image/png", "tamano": 2048, "ruta": ruta}

    async def correr() -> dict:  # type: ignore[type-arg]
        rid = await runner.start(sid, "¿qué ves?", adjuntos=[adj])
        return (await runner.wait(rid))["data"]

    run = asyncio.run(correr())
    llamada = _llamadas(argv_log)[0]
    assert llamada["stdin"].startswith("¿qué ves?\n\nArchivos adjuntos")
    assert f"- foto.png (image/png, 2 KB): {ruta}" in llamada["stdin"]
    assert run["prompt"] == "¿qué ves?"
    publico = {"id": "ab", "nombre": "foto.png", "tipo": "image/png", "tamano": 2048}
    assert run["adjuntos"] == [publico]
    assert cfg.adjuntos_dir.is_dir()


def test_start_lleva_el_mensaje_del_usuario(cfg: Config, store: Store, tmp_path: Path) -> None:
    """El `start` puede llegar a la web antes que la respuesta del POST: trae lo que escribió
    el usuario (lo que se ve, sin rutas del PC) para que su mensaje salga ya en el hilo."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    adj = {"id": "ab", "nombre": "foto.png", "tipo": "image/png", "tamano": 2048, "ruta": "/pc/ab"}

    async def correr() -> list[dict]:  # type: ignore[type-arg]
        eventos: list[dict] = []  # type: ignore[type-arg]

        async def lector() -> None:
            async for ev in runner.subscribe(sid):
                if ev["type"] == "start":
                    eventos.append(ev)
                if ev["type"] == "done" and len(eventos) == 2:
                    return

        tarea = asyncio.create_task(lector())
        await asyncio.sleep(0)
        await runner.start(sid, "prompt largo", display="lo que ve", adjuntos=[adj])
        await runner.start(sid, "sin display")
        await asyncio.wait_for(tarea, 5)
        return eventos

    a, b = asyncio.run(correr())
    publico = {"id": "ab", "nombre": "foto.png", "tipo": "image/png", "tamano": 2048}
    assert a["texto"] == "lo que ve" and a["adjuntos"] == [publico]
    assert b["texto"] == "sin display" and b["adjuntos"] == []


def test_el_run_guarda_la_tarea_de_su_sesion(cfg: Config, store: Store, tmp_path: Path) -> None:
    """El enlace ejecución → tarea es un campo del run, no algo que deducir del texto.
    El `tamano` de una sesión de revisión es el de la revisión: no se copia al run."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    trabajo = runner.new_session("web", "x", "DEMO-7", "web-cto")
    store.update("sessions", trabajo, {"tamano": "M"}, store.get("sessions", trabajo)["version"])  # type: ignore[index]
    revision = runner.new_session("web", "y", "DEMO-7", "web-cos")
    store.update(
        "sessions",
        revision,
        {"review": "DEMO-7", "tamano": "S"},
        store.get("sessions", revision)["version"],
    )  # type: ignore[index]
    libre = runner.new_session("web", "z", None, "web-cto")

    async def correr() -> None:
        for sid in (trabajo, revision, libre):
            await runner.start(sid, "hola")

    asyncio.run(correr())
    por_sesion = {d["data"]["session"]: d["data"] for d in store.list("runs")}
    assert (por_sesion[trabajo]["tarea"], por_sesion[trabajo]["tamano"]) == ("DEMO-7", "M")
    assert por_sesion[revision]["tarea"] == "DEMO-7" and "tamano" not in por_sesion[revision]
    assert "tarea" not in por_sesion[libre]


def test_argv_da_acceso_a_la_carpeta_de_adjuntos(cfg: Config, tmp_path: Path) -> None:
    argv = _argv(cfg, tmp_path, resume=False)
    pares = list(itertools.pairwise(argv))
    assert ("--add-dir", str(cfg.adjuntos_dir)) in pares


def test_display_vacio_no_se_sustituye(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def correr() -> dict:  # type: ignore[type-arg]
        rid = await runner.start(sid, "contexto largo", display="")
        return (await runner.wait(rid))["data"]

    assert asyncio.run(correr())["display"] == ""


def test_run_guarda_uso_de_la_suscripcion(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_USO", "0.56")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web-cos")
    run = asyncio.run(_correr(runner, sid))
    assert run["status"] == "done"
    uso = store.get("uso", "claude")["data"]  # type: ignore[index]
    assert uso["windows"]["seven_day"]["utilization"] == 0.56
    assert uso["source"] == "run"


async def _hasta_el_directo(runner: Runner, sid: str) -> None:
    """Espera a que el run en marcha haya emitido el resultado de su herramienta."""
    async for ev in runner.subscribe(sid):
        if ev["type"] == "tool_result":
            return


def test_parar_mata_el_run_y_guarda_lo_hecho(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time

    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "30")
    cfg.run_timeout_s = 60
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def parar() -> tuple[int, dict]:  # type: ignore[type-arg]
        rid = await runner.start(sid, "hola")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        n = await runner.stop(sid)
        return n, (await asyncio.wait_for(runner.wait(rid), 10))["data"]

    t0 = time.monotonic()
    n, run = asyncio.run(parar())
    assert time.monotonic() - t0 < 15
    assert n == 1
    assert run["status"] == "stopped"
    assert "error" not in run
    assert run["steps"][0] == {"type": "text", "text": "Hola "}
    assert not runner.busy(sid)
    # Sin `result`, quedan los tokens que se vieron en el directo, marcados como parciales.
    assert run["tokens"] == {
        "claude-sonnet-5-5": {"input": 5, "output": 1, "cacheRead": 100, "cacheWrite": 50}
    }
    assert run["tokensParciales"] is True


def test_parar_cancela_los_encolados_y_la_sesion_sigue(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "30")
    cfg.run_timeout_s = 60
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def parar() -> tuple[int, dict, dict, dict]:  # type: ignore[type-arg]
        r1 = await runner.start(sid, "uno")
        r2 = await runner.start(sid, "dos")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        n = await runner.stop(sid)
        d1 = (await asyncio.wait_for(runner.wait(r1), 10))["data"]
        d2 = (await asyncio.wait_for(runner.wait(r2), 10))["data"]
        monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "0")
        r3 = await runner.start(sid, "tres")
        return n, d1, d2, (await asyncio.wait_for(runner.wait(r3), 10))["data"]

    n, d1, d2, d3 = asyncio.run(parar())
    assert n == 2
    assert (d1["status"], d2["status"]) == ("stopped", "stopped")
    assert d3["status"] == "done"
    llamadas = _llamadas(argv_log)
    assert [c["stdin"] for c in llamadas] == ["uno", "tres"]  # «dos» no llegó a lanzarse
    assert "--resume" in llamadas[1]["argv"]


def test_parar_publica_done_de_cada_run(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "30")
    cfg.run_timeout_s = 60
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def parar() -> list[tuple[str, str]]:
        hechos: list[tuple[str, str]] = []

        async def oir() -> None:
            async for ev in runner.subscribe(sid):
                if ev["type"] == "done":
                    hechos.append((ev["run"]["id"], ev["run"]["data"]["status"]))
                    if len(hechos) == 2:
                        return

        oyente = asyncio.create_task(oir())
        r1 = await runner.start(sid, "uno")
        r2 = await runner.start(sid, "dos")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        await runner.stop(sid)
        await asyncio.wait_for(oyente, 10)
        assert {r for r, _ in hechos} == {r1, r2}
        return hechos

    assert {st for _, st in asyncio.run(parar())} == {"stopped"}


def test_parar_sin_nada_en_marcha(cfg: Config, store: Store, tmp_path: Path) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    assert asyncio.run(runner.stop(sid)) == 0


def test_parar_mientras_arranca_lo_mata_sin_respuesta(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def parar() -> tuple[int, dict]:  # type: ignore[type-arg]
        rid = await runner.start(sid, "hola")
        async for ev in runner.subscribe(sid):  # `start` sale antes de lanzar el proceso
            if ev["type"] == "start":
                break
        n = await runner.stop(sid)
        return n, (await asyncio.wait_for(runner.wait(rid), 10))["data"]

    n, run = asyncio.run(parar())
    assert (n, run["status"]) == (1, "stopped")
    # El prompt puede haber entrado ya (se escribe antes de lanzar); lo que no puede es seguir vivo.
    assert "result" not in run
    assert not run.get("pid") or not Path(f"/proc/{run['pid']}").exists()


def test_parar_tras_el_resultado_no_cambia_nada(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SLOW_EXIT", "5")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def parar() -> tuple[int, dict]:  # type: ignore[type-arg]
        rid = await runner.start(sid, "hola")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        await asyncio.sleep(0.5)  # el result ya llegó; el proceso sigue en su salida lenta
        n = await runner.stop(sid)
        return n, (await asyncio.wait_for(runner.wait(rid), 15))["data"]

    n, run = asyncio.run(parar())
    assert (n, run["status"]) == (0, "done")


def test_parar_con_result_de_error_al_cortar_es_stopped(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "30")
    monkeypatch.setenv("FAKE_CLAUDE_TERM_RESULT", "1")
    cfg.run_timeout_s = 60
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def parar() -> dict:  # type: ignore[type-arg]
        rid = await runner.start(sid, "hola")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        await runner.stop(sid)
        return (await asyncio.wait_for(runner.wait(rid), 10))["data"]

    run = asyncio.run(parar())
    assert run["status"] == "stopped"
    assert "error" not in run


def test_argv_sin_tope_de_turnos_por_defecto(cfg: Config, tmp_path: Path) -> None:
    # Como Claude Code en el PC: sin límite de pasos. Con 80, las tareas de código largas acababan
    # en error_max_turns a medias; el tope real es run_timeout_s.
    assert cfg.max_turns is None
    assert "--max-turns" not in _argv(cfg, tmp_path, resume=False)


def test_argv_tope_de_turnos_si_se_configura(cfg: Config, tmp_path: Path) -> None:
    cfg.max_turns = 40
    argv = _argv(cfg, tmp_path, resume=False)
    assert argv[argv.index("--max-turns") + 1] == "40"


def test_run_guarda_el_contexto_de_la_sesion(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_CONTEXTO", "50000")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web-cos")

    async def correr() -> list[dict]:  # type: ignore[type-arg]
        vistos: list[dict] = []  # type: ignore[type-arg]

        async def oir() -> None:
            async for ev in runner.subscribe(sid):
                vistos.append(ev)
                if ev["type"] == "done":
                    return

        oyente = asyncio.create_task(oir())
        await asyncio.sleep(0)
        await runner.wait(await runner.start(sid, "hola"))
        await asyncio.wait_for(oyente, 5)
        return vistos

    vistos = asyncio.run(correr())
    ctx = store.get("sessions", sid)["data"]["contexto"]  # type: ignore[index]
    assert ctx["tokens"] == 50000 and ctx["ventana"] == 200000  # el subagente no cuenta
    directo = [e for e in vistos if e["type"] == "contexto"]
    assert directo[-1]["tokens"] == 50000 and directo[-1]["ventana"] == 200000


def test_compactar_baja_el_contexto_y_lo_anota_en_el_hilo(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web-cos")
    store.update("sessions", sid, {"contexto": {"tokens": 150000, "ventana": 200000}}, 1)
    run = asyncio.run(_correr(runner, sid, "/compact"))
    assert run["status"] == "done"
    assert _llamadas(argv_log)[0]["stdin"] == "/compact"
    ctx = store.get("sessions", sid)["data"]["contexto"]  # type: ignore[index]
    assert ctx["tokens"] == 4000 and ctx["ventana"] == 200000
    assert ctx["compactado"]["antes"] == 150000
    assert "Conversación compactada" in run["steps"][0]["text"]


def test_subagente_con_su_ficha_en_directo_y_en_el_historial(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_AGENT", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def escuchar() -> list[dict]:  # type: ignore[type-arg]
        eventos: list[dict] = []  # type: ignore[type-arg]

        async def lector() -> None:
            async for ev in runner.subscribe(sid):
                eventos.append(ev)
                if ev["type"] == "done":
                    return

        tarea = asyncio.create_task(lector())
        await asyncio.sleep(0)
        await runner.start(sid, "hola")
        await asyncio.wait_for(tarea, 5)
        return eventos

    eventos = asyncio.run(escuchar())
    progreso = [e for e in eventos if e["type"] == "agent"]
    assert progreso and progreso[-1]["agent"]["activity"] == "Running git diff"
    fin = next(e for e in eventos if e["type"] == "tool_result" and e["id"] == "toolu_a")
    assert fin["output"] == "APROBADO sin hallazgos"
    assert fin["agent"]["model"] == "claude-opus-5-5" and fin["agent"]["tokens"] == 2000
    (run,) = [d["data"] for d in store.query("runs", [("session", "==", sid)])]
    paso = next(p for p in run["steps"] if p.get("id") == "toolu_a")
    assert paso["agent"]["status"] == "completed" and paso["agent"]["tools"] == 2
    assert paso["agent"]["activity"] == "Running git diff"


def test_subagentes_vivos_lista_los_que_siguen_en_marcha(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    assert runner.subagentes_vivos("s") == []
    runner._en_curso["s"] = [
        {"type": "agent", "id": "a", "agent": {"type": "cpo", "status": "running", "model": "opus",
                                                "description": "revisa", "activity": "leyendo",
                                                "startedAt": "2026-12-01T10:00:00Z"}},
        {"type": "agent", "id": "b", "agent": {"type": "cto", "status": "completed"}},
        {"type": "text", "delta": "hola"},
        {"type": "agent", "id": "a", "agent": {"type": "cpo", "status": "running",
                                                "activity": "escribiendo"}},
    ]  # fmt: skip
    (vivo,) = runner.subagentes_vivos("s")
    assert vivo["tipo"] == "cpo" and vivo["actividad"] == "escribiendo"  # su último evento
    assert vivo["descripcion"] == "" and vivo["modelo"] is None


def test_actividad_dice_que_herramienta_usa_el_run_en_curso_sin_su_contenido(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    assert runner.actividad("s") is None  # sin run en curso
    runner._en_curso["s"] = [{"type": "start"}]
    assert runner.actividad("s") == {"herramienta": "", "pasos": 0}  # pensando
    runner._en_curso["s"] += [
        {"type": "tool", "name": "WebSearch", "input": {"query": "secreto"}},
        {"type": "tool", "name": "Read", "parent": "agente"},  # de un subagente: no cuenta
        {"type": "text", "delta": "hola"},
    ]
    act = runner.actividad("s")
    assert act == {"herramienta": "WebSearch", "pasos": 1}
    assert "secreto" not in str(act)


def test_el_modelo_de_la_sesion_se_lee_en_cada_run(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto", model="opus")
    asyncio.run(_correr(runner, sid))
    doc = store.get("sessions", sid)
    assert doc is not None
    store.update("sessions", sid, {"model": "haiku"}, doc["version"])
    asyncio.run(_correr(runner, sid))
    modelos = [c["argv"][c["argv"].index("--model") + 1] for c in _llamadas(argv_log)]
    assert modelos == ["opus", "haiku"]


# --- hora del último mensaje ----------------------------------------------------------


def test_ultimo_mensaje_al_enviar_y_al_responder(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(_correr(runner, sid))
    s = store.get("sessions", sid)
    assert s is not None
    assert s["data"]["lastMessageAt"] == run["endedAt"]  # la respuesta de Claude, la última
    assert s["data"]["lastMessageAt"] >= run["createdAt"]


def test_ultimo_mensaje_al_encolar(cfg: Config, store: Store, tmp_path: Path) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def encolar() -> str:
        rid = await runner.start(sid, "hola")
        s = store.get("sessions", sid)
        assert s is not None
        creado = store.get("runs", rid)["data"]["createdAt"]  # type: ignore[index]
        assert s["data"]["lastMessageAt"] == creado
        await runner.stop(sid)
        return rid

    asyncio.run(encolar())


def test_rellenar_actividad_de_las_antiguas(cfg: Config, store: Store, tmp_path: Path) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    store.set("sessions", "vieja", {"title": "a", "createdAt": "2026-11-01T10:00:00Z"}, None)
    store.set("sessions", "sin-runs", {"title": "b", "createdAt": "2026-11-02T10:00:00Z"}, None)
    store.set("sessions", "nueva", {"title": "c", "lastMessageAt": "2026-11-20T10:00:00Z"}, None)
    for rid, fin in (("r1", "2026-11-05T10:00:00Z"), ("r2", "2026-11-09T10:00:00Z")):
        store.set(
            "runs",
            rid,
            {"session": "vieja", "createdAt": "2026-11-03T10:00:00Z", "endedAt": fin},
            None,
        )
    assert runner.rellenar_actividad() == 2
    at = {d["id"]: d["data"]["lastMessageAt"] for d in store.list("sessions")}
    assert at == {
        "vieja": "2026-11-09T10:00:00Z",
        "sin-runs": "2026-11-02T10:00:00Z",
        "nueva": "2026-11-20T10:00:00Z",
    }
    assert runner.rellenar_actividad() == 0


def test_mensaje_de_claude_a_mitad_del_run_sube_la_conversacion(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # La conversación en la que Claude está escribiendo sube ya, sin esperar al final.
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    escrituras: list[str] = []
    original = runner._ultimo_mensaje

    def espiar(session_id: str, at: str) -> None:
        escrituras.append(at)
        original(session_id, at)

    monkeypatch.setattr(runner, "_ultimo_mensaje", espiar)

    async def correr() -> tuple[str, str]:
        rid = await runner.start(sid, "hola")
        enviado = store.get("sessions", sid)["data"]["lastMessageAt"]  # type: ignore[index]
        a_mitad = enviado
        for _ in range(100):  # hasta 5 s: el falso emite sus mensajes y espera 1 s antes del result
            await asyncio.sleep(0.05)
            a_mitad = store.get("sessions", sid)["data"]["lastMessageAt"]  # type: ignore[index]
            if a_mitad != enviado:
                break
        await runner.wait(rid)
        return enviado, a_mitad

    enviado, a_mitad = asyncio.run(correr())
    assert a_mitad > enviado
    # el falso emite 2 mensajes de Claude seguidos: el latido los junta en una escritura
    assert len(escrituras) == 2  # 1 al enviar + 1 durante el run (el final va por _ultimo)


def test_releer_el_log_tras_un_reinicio_no_sube_la_conversacion(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bandeja.contexto import Contexto
    from bandeja.hilo import Pasos
    from bandeja.runner import Uso

    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    llamadas: list[str] = []
    monkeypatch.setattr(runner, "_ultimo_mensaje", lambda s, at: llamadas.append(s))
    linea = json.dumps({"type": "assistant", "message": {"content": []}}).encode() + b"\n"

    async def leer(uso_desde: int) -> None:
        async def lineas():  # type: ignore[no-untyped-def]
            yield len(linea), linea

        await runner._leer_eventos(lineas(), sid, True, Pasos(""), Uso(), Contexto(), uso_desde)

    asyncio.run(leer(uso_desde=len(linea)))  # ya leída antes del reinicio
    assert llamadas == []
    asyncio.run(leer(uso_desde=0))  # nueva
    assert llamadas == [sid]


# --- preguntas con botones ------------------------------------------------------------


def test_run_con_pregunta_guarda_la_tarjeta_y_deja_la_pregunta_pendiente_en_la_sesion(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_PREGUNTA", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")
    run = asyncio.run(_correr(runner, sid, "elige un color"))
    paso = next(p for p in run["steps"] if p.get("id") == "toolu_q1")
    assert paso["pregunta"][0]["header"] == "Color"
    assert paso["pregunta"][0]["options"][0]["label"] == "Azul (Recomendada)"
    sesion = store.get("sessions", sid)
    assert sesion is not None
    pendiente = sesion["data"]["preguntaPendiente"]
    assert pendiente["tool"] == "toolu_q1" and pendiente["at"] == run["endedAt"]
    (rid,) = [d["id"] for d in store.query("runs", [("session", "==", sid)])]
    assert pendiente["run"] == rid


def test_run_que_acaba_con_pregunta_en_texto_la_deja_pendiente_para_el_mazo(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_FINAL", "Tarea lista. ¿Arranco ya o no?")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")
    run = asyncio.run(_correr(runner, sid, "hola"))
    paso = next(p for p in run["steps"] if p.get("enTexto"))
    assert paso["pregunta"][0]["question"] == "Tarea lista. ¿Arranco ya o no?"
    sesion = store.get("sessions", sid)
    assert sesion is not None
    pendiente = sesion["data"]["preguntaPendiente"]
    assert pendiente["tool"] == paso["id"] and pendiente["enTexto"] is True

    # Sale en el Feed con respuestas que la contestan y la elegida llega a la conversación.
    (carta,) = preguntas_chat(store, None)
    assert [o["label"] for o in carta["questions"][0]["options"]] == ["Sí", "No"]
    respuesta = "Respuestas del usuario:\n- Pregunta: Sí"

    async def contestar() -> dict:  # type: ignore[type-arg]
        rid = await runner.start(sid, respuesta, responde_a=carta["id"])
        return (await runner.wait(rid))["data"]

    segundo = asyncio.run(contestar())
    assert segundo["respondeA"] == carta["id"] and segundo["prompt"] == respuesta
    assert "Pregunta: S" in argv_log.read_text(encoding="utf-8")


def test_run_que_acaba_pidiendo_un_paso_en_el_pc_lo_deja_en_el_feed(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si el runner no mira el texto final, el comando que espera al usuario se queda en el chat."""
    monkeypatch.setenv(
        "FAKE_CLAUDE_FINAL", "Pega esto en tu terminal:\n\n```bash\ngh auth login\n```"
    )
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")
    asyncio.run(_correr(runner, sid, "hola"))
    (carta,) = preguntas_chat(store, None)
    assert carta["bloqueoPc"] is True
    assert carta["questions"][0]["pasos"] == [{"comando": "gh auth login"}]


def test_un_mensaje_que_pide_un_paso_y_pregunta_deja_las_dos_cartas(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si el paso tapa la pregunta, el usuario no sabe que Claude espera su decisión."""
    monkeypatch.setenv(
        "FAKE_CLAUDE_FINAL",
        "Pega esto en tu terminal:\n\n```bash\nmake demo\n```\n\n¿Publico ya la versión nueva?",
    )
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")
    asyncio.run(_correr(runner, sid, "hola"))
    assert sorted(c["bloqueoPc"] for c in preguntas_chat(store, None)) == [False, True]


@pytest.mark.parametrize("primero", ["hecho", "ajustar"])
def test_resolver_la_imagen_o_el_paso_no_quita_la_otra_carta(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
    primero: str,
) -> None:
    """Si contestar una carta borra la otra, el paso se queda sin hacer o la imagen sin ver."""
    monkeypatch.setenv(
        "FAKE_CLAUDE_FINAL", "Pega esto en tu terminal:\n\n```bash\ngh auth login\n```"
    )
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")
    asyncio.run(_correr(runner, sid, "hola"))
    (d,) = store.query("runs", [("session", "==", sid)])
    ficha = {"clase": "imagen", "id": "a" * 32, "titulo": "Web", "para": "mirar"}
    pasos = [{"type": "tool", "id": "m", "visual": ficha}, *d["data"]["steps"]]
    store.update("runs", d["id"], {"steps": pasos}, d["version"])

    def cartas() -> tuple[int, int]:
        b = items(store, None, datetime.now(UTC))
        assert all(c["visuales"] == [] for c in b["preguntas_chat"])
        return len(b["preguntas_chat"]), len(b["visuales_por_juzgar"])

    assert cartas() == (1, 1)
    (carta,) = preguntas_chat(store, None)
    monkeypatch.setenv("FAKE_CLAUDE_FINAL", "Vale.")
    como = {"responde_a": carta["id"]} if primero == "hecho" else {"deja_pendientes": True}

    async def contestar() -> None:
        await runner.wait(await runner.start(sid, "Vale", **como))  # type: ignore[arg-type]
        if primero == "ajustar":
            store.set("veredictos", "a" * 32, {"session": sid, "tipo": "ajustar"}, None)

    asyncio.run(contestar())
    # «Ajustar» ya juzga la imagen: lo que queda es el paso
    assert cartas() == ((0, 1) if primero == "hecho" else (1, 0))


def test_la_imagen_sigue_en_el_feed_hasta_que_se_juzga(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si «Hecho» o una pregunta posterior se llevan la imagen, el usuario no la ve nunca."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")

    def turno(final: str, imagen: str = "", **como: Any) -> None:
        monkeypatch.setenv("FAKE_CLAUDE_FINAL", final)

        async def enviar() -> str:
            rid = await runner.start(sid, "x", **como)
            await runner.wait(rid)
            return rid

        d = store.get("runs", asyncio.run(enviar()))
        assert d is not None
        if imagen:
            # Dos imágenes distintas: con el mismo título, la última sustituiría a la primera
            ficha = {"clase": "imagen", "id": imagen * 32, "titulo": f"Web {imagen}"}
            ficha["para"] = "mirar"
            pasos = [{"type": "tool", "id": "m", "visual": ficha}, *d["data"]["steps"]]
            store.update("runs", d["id"], {"steps": pasos}, d["version"])

    def imagenes() -> list[str]:
        b = items(store, None, datetime.now(UTC))
        return sorted(v["id"][0] for v in b["visuales_por_juzgar"])

    def carta() -> str:
        return preguntas_chat(store, None)[-1]["id"]

    turno("Pega esto en tu terminal:\n\n```bash\ngh auth login\n```", "a")
    turno("Corregida.", "b", deja_pendientes=True)  # ajusta otra: el paso sigue
    assert imagenes() == ["a", "b"]
    turno("Comprobado. ¿Publico ya la versión nueva?", responde_a=carta())
    assert imagenes() == ["a", "b"]
    turno("Vale.", responde_a=carta())
    assert imagenes() == ["a", "b"]
    turno("Vale.")  # un mensaje suyo sí las deja atrás
    assert imagenes() == []


def test_lo_ensenado_sale_en_el_feed_sin_esperar_a_que_acabe_el_turno(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Un turno puede durar horas: si la carta espera al final, el usuario no sabe que tiene algo
    que mirar. Al acabar sigue siendo la misma carta, una sola vez."""
    monkeypatch.setenv("FAKE_CLAUDE_MUESTRA", "a" * 32)
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "3")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")

    def claves() -> list[str]:
        b = items(store.foto(), None, datetime.now(UTC))
        return [v["key"] for v in b["visuales_por_juzgar"]]

    async def turno() -> str:
        rid = await runner.start(sid, "hola")
        async with asyncio.timeout(10):
            while not claves():
                await asyncio.sleep(0.05)
        run = store.get("runs", rid)
        assert run is not None and run["data"]["status"] == "running"
        assert claves() == ["v:" + "a" * 32]
        assert "/tmp/a.png" not in json.dumps(run["data"]["ensenado"])  # ni rutas del equipo
        await runner.wait(rid)
        return rid

    run = store.get("runs", asyncio.run(turno()))
    assert run is not None and run["data"]["status"] == "done"
    assert "ensenado" not in run["data"]
    assert claves() == ["v:" + "a" * 32]


def test_run_fallido_con_pregunta_en_texto_no_la_sube_al_mazo(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_FINAL", "Algo falló. ¿Arranco ya o no?")
    monkeypatch.setenv("FAKE_CLAUDE_FAIL", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")
    run = asyncio.run(_correr(runner, sid, "hola"))
    assert not any(p.get("enTexto") for p in run["steps"])
    sesion = store.get("sessions", sid)
    assert sesion is not None and "preguntaPendiente" not in sesion["data"]


def test_cualquier_mensaje_del_usuario_cierra_la_pregunta_pendiente(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_PREGUNTA", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")
    asyncio.run(_correr(runner, sid, "elige un color"))
    monkeypatch.delenv("FAKE_CLAUDE_PREGUNTA")
    asyncio.run(_correr(runner, sid, "otra cosa"))  # no era la respuesta, pero la sustituye
    sesion = store.get("sessions", sid)
    assert sesion is not None and "preguntaPendiente" not in sesion["data"]


def test_respuesta_a_la_pregunta_se_guarda_en_el_run(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_PREGUNTA", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")
    asyncio.run(_correr(runner, sid, "elige un color"))
    monkeypatch.delenv("FAKE_CLAUDE_PREGUNTA")
    respuestas = [{"header": "Color", "elegidas": ["Azul"], "nota": ""}]

    async def responder() -> dict:  # type: ignore[type-arg]
        rid = await runner.start(
            sid,
            "Respuestas del usuario:\n- Color: Azul",
            responde_a="toolu_q1",
            respuestas=respuestas,
        )
        return (await runner.wait(rid))["data"]

    run = asyncio.run(responder())
    assert run["respondeA"] == "toolu_q1" and run["respuestas"] == respuestas
    assert run["prompt"].startswith("Respuestas del usuario")
    # Un mensaje normal no lleva el campo.
    normal = asyncio.run(_correr(runner, sid, "hola"))
    assert "respondeA" not in normal and "respuestas" not in normal


def test_pregunta_de_un_run_que_ya_tiene_mensaje_posterior_no_queda_pendiente(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # el usuario escribe mientras el run con la pregunta aún corre y el siguiente run NO pregunta: la
    # pregunta ya no es lo último y no debe quedar pendiente en la Bandeja. (Sin la guarda de
    # `posteriores` en `_pregunta_pendiente`, este test falla.)
    monkeypatch.setenv("FAKE_CLAUDE_PREGUNTA", "1")
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "0.3")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")

    async def doble() -> None:
        r1 = await runner.start(sid, "elige un color")
        await asyncio.sleep(0.05)
        r2 = await runner.start(sid, "mejor, el rojo")  # no dice «elige»: el falso no pregunta
        await runner.wait(r1)
        await runner.wait(r2)

    asyncio.run(doble())
    runs = {d["id"]: d["data"] for d in store.query("runs", [("session", "==", sid)])}
    con_pregunta = [r for r in runs.values() if any(p.get("pregunta") for p in r["steps"])]
    assert len(runs) == 2 and len(con_pregunta) == 1  # el primero preguntó; el segundo, no
    sesion = store.get("sessions", sid)
    assert sesion is not None and "preguntaPendiente" not in sesion["data"]


def test_el_evento_start_de_una_respuesta_lleva_a_que_pregunta_contesta(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    # Otro dispositivo contesta: el directo debe poder marcar la tarjeta como respondida.
    import bandeja.runner as mod

    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")
    resp = [{"header": "Color", "elegidas": ["Azul"], "otra": "", "nota": ""}]
    run = {
        "prompt": "Respuestas del usuario:\n- Color: Azul",
        "respondeA": "q1",
        "respuestas": resp,
    }
    ev = mod._evento_start("r1", run)
    assert ev["respondeA"] == "q1" and ev["respuestas"] == resp
    assert "respondeA" not in mod._evento_start("r2", {"prompt": "hola"})
    assert sid


def test_el_servidor_mcp_no_carga_codigo_de_la_carpeta_del_run(tmp_path: Path) -> None:
    """`python -m` pone el cwd en sys.path[0]: un `json.py` en el repo rompería los botones (o
    ejecutaría código del repo). Con `-P` no."""
    import subprocess

    import bandeja.runner as mod

    (tmp_path / "json.py").write_text("raise SystemExit(3)\n")
    servidor = json.loads(mod.mcp_config())["mcpServers"]["bandeja"]
    assert servidor["args"][0] == "-P"
    r = subprocess.run(
        [servidor["command"], *servidor["args"]],
        input='{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n',
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={**os.environ, **servidor["env"]},
        timeout=20,
        check=False,
    )
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["result"]["tools"][0]["name"] == "preguntar"


def test_la_regla_de_preguntas_respeta_la_autonomia_por_defecto(
    cfg: Config, tmp_path: Path
) -> None:
    """Solo lo del usuario, una vez, la recomendada primera, y no para aprobar planes."""
    argv = _argv(cfg, tmp_path, resume=False)
    regla = argv[argv.index("--append-system-prompt") + 1]
    for texto in (
        "legal, irreversible, estrategia",
        "una vez",
        "primera",
        "(Recomendada)",
        "todo lo reversible",
        "solo si lo que queda depende de ella",
        "Nunca para aprobar planes o diseños",
        "Un subagente no llama a mcp__bandeja__preguntar",
    ):
        assert texto in regla, texto
    assert "termina tu turno justo después" not in regla  # chocaba con «sigue con lo demás»


def test_la_sesion_lleva_los_subagentes_en_marcha(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # La lista del chat enseña cuántos subagentes tiene en marcha cada conversación.
    monkeypatch.setenv("FAKE_CLAUDE_AGENT", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    vistos: list[int] = []
    original = runner._actualizar

    def espia(coll: str, doc_id: str, cambios: dict) -> Doc:  # type: ignore[type-arg]
        if coll == "sessions" and "subagentes" in cambios:
            vistos.append(cambios["subagentes"])
        return original(coll, doc_id, cambios)

    monkeypatch.setattr(runner, "_actualizar", espia)

    async def uno() -> None:
        await runner.wait(await runner.start(sid, "hola"))

    asyncio.run(uno())
    # 0 al empezar; 1 mientras el subagente trabaja (una sola escritura aunque haya progreso);
    # 0 cuando acaba; y 0 otra vez al cerrar el run, que siempre lo deja a cero.
    assert vistos == [0, 1, 0, 0]
    assert store.get("sessions", sid)["data"]["subagentes"] == 0  # type: ignore[index]


def test_result_vacio_antes_del_turno_no_corta_la_respuesta(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Al retomar una sesión que dejó subagentes en segundo plano, `claude` avisa de que se
    cortaron y cierra un `result` vacío sin turnos antes del turno de verdad. Quedarse con ese
    era la respuesta «(sin texto)»: se espera al `result` del turno."""
    import bandeja.runner as mod

    monkeypatch.setattr(mod, "ESPERA_MUERTE_S", 0.5)  # antes, se mataba a `claude` tras esto
    monkeypatch.setenv("FAKE_CLAUDE_PRETURNO", "1.5")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(asyncio.wait_for(_correr(runner, sid), 15))
    assert run["status"] == "done"
    assert run["result"] == "Hola"
    assert any(p["type"] == "text" for p in run["steps"])


def test_result_vacio_y_claude_acaba_es_done_sin_esperar_al_tope(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_PRETURNO", "solo")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(asyncio.wait_for(_correr(runner, sid), 10))
    assert run["status"] == "done"
    assert run["result"] == ""


def test_result_vacio_y_nada_despues_no_espera_al_tope(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si tras el `result` vacío no empieza ningún turno, se da por bueno pasado un rato."""
    import time

    import bandeja.runner as mod

    monkeypatch.setattr(mod, "ESPERA_TURNO_S", 0.5)
    monkeypatch.setattr(mod, "ESPERA_MUERTE_S", 0.5)
    monkeypatch.setenv("FAKE_CLAUDE_PRETURNO", "colgado")
    cfg.run_timeout_s = 30
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    t0 = time.monotonic()
    run = asyncio.run(asyncio.wait_for(_correr(runner, sid), 20))
    assert run["status"] == "done"
    assert time.monotonic() - t0 < 10


def test_la_espera_corta_tras_un_result_vacio_vence_aunque_haya_latidos(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El latido de la vigilancia (cada `LATIDO_S`) no reinicia el plazo de `ESPERA_TURNO_S`: con el
    latido más corto que la espera, el run se cierra como `done` a tiempo (antes se quedaba
    «trabajando» hasta que la vigilancia lo cortaba a los 20 min)."""
    import time

    import bandeja.runner as mod

    monkeypatch.setattr(mod, "LATIDO_S", 0.2)
    monkeypatch.setattr(mod, "ESPERA_TURNO_S", 1.0)  # mayor que el latido, como en producción
    monkeypatch.setattr(mod, "ESPERA_MUERTE_S", 0.5)
    monkeypatch.setenv("FAKE_CLAUDE_PRETURNO", "colgado")
    cfg.run_timeout_s = 30
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    t0 = time.monotonic()
    run = asyncio.run(asyncio.wait_for(_correr(runner, sid), 12))
    assert run["status"] == "done"
    assert time.monotonic() - t0 < 8


def test_result_vacio_y_turno_que_empieza_compactando_no_corta(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Una compactación puede tardar minutos casi sin escribir: no cuenta la espera del turno."""
    import bandeja.runner as mod

    monkeypatch.setattr(mod, "ESPERA_TURNO_S", 0.5)  # la compactación del falso dura 1,5 s
    monkeypatch.setattr(mod, "ESPERA_MUERTE_S", 0.5)
    monkeypatch.setenv("FAKE_CLAUDE_PRETURNO", "compacta")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(asyncio.wait_for(_correr(runner, sid), 15))
    assert (run["status"], run["result"]) == ("done", "Hola")


def test_parar_tras_el_result_vacio_es_parado_y_no_hecho(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_PRETURNO", "colgado")
    cfg.run_timeout_s = 60
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def parar() -> dict:  # type: ignore[type-arg]
        rid = await runner.start(sid, "hola")
        log = cfg.runs_dir / f"{rid}.jsonl"
        while not (log.is_file() and '"num_turns": 0' in log.read_text()):
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.3)  # que el núcleo lo haya leído
        await runner.stop(sid)
        return (await asyncio.wait_for(runner.wait(rid), 10))["data"]

    run = asyncio.run(asyncio.wait_for(parar(), 20))
    assert run["status"] == "stopped"


# --- Lo que el usuario escribe mientras Claude trabaja --------------------------------------


def _textos(run: dict) -> str:  # type: ignore[type-arg]
    return "".join(p.get("text", "") for p in run["steps"] if p["type"] == "text")


def test_mensaje_a_mitad_entra_en_el_mismo_proceso(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Como en Claude Code: el mensaje llega a Claude entre herramientas, sin esperar a que acabe.
    El run en curso se cierra al entrar el mensaje y su respuesta va en el run del mensaje."""
    monkeypatch.setenv("FAKE_CLAUDE_ESPERA_MENSAJE", "5")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def correr() -> tuple[dict, dict, list[str]]:  # type: ignore[type-arg]
        tipos: list[str] = []

        async def oir() -> None:
            async for ev in runner.subscribe(sid):
                tipos.append(f"{ev['type']}:{ev.get('run') or (ev.get('run') or {})}")

        r1 = await runner.start(sid, "uno")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        oyente = asyncio.create_task(oir())
        await asyncio.sleep(0)
        r2 = await runner.start(sid, "dos")
        d = store.get("runs", r2)["data"]  # type: ignore[index]
        assert (d["status"], d["inyectado"]) == ("queued", True)
        d1 = (await asyncio.wait_for(runner.wait(r1), 10))["data"]
        d2 = (await asyncio.wait_for(runner.wait(r2), 10))["data"]
        oyente.cancel()
        return d1 | {"id": r1}, d2 | {"id": r2}, tipos

    d1, d2, tipos = asyncio.run(correr())
    assert len(_llamadas(argv_log)) == 1  # un solo `claude`
    assert d1["status"] == "done" and d1["continuaEn"] == d2["id"]
    assert "tokens" not in d1  # el `result` (con todo el proceso) es del último run
    assert "entendido" not in _textos(d1)
    assert d2["status"] == "done"
    assert "Sobre «dos»: entendido." in _textos(d2)
    assert d2["result"] == "Hola"
    assert d2["tokens"]["claude-sonnet-5-5"]["output"] == 40
    assert d2["logDesde"] > 0 and d2["log"] == d1["log"]
    assert d2["startedAt"] >= d1["endedAt"]
    assert f"start:{d2['id']}" in tipos


@pytest.mark.parametrize(
    ("version", "compactando", "corta"),
    [("2.1.354", "", True), ("2.1.280", "", False), ("2.1.354", "1", False)],
)
def test_mensaje_a_mitad_se_lee_ya(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    version: str,
    compactando: str,
    corta: bool,
) -> None:
    """Si no va como «ya», el mensaje espera minutos a que acabe la herramienta en marcha; si el
    turno que se corta para leerlo cuenta como fallo, el chat enseña un error que no lo es. Con un
    `claude` antiguo («ya» mataría el comando) o compactando, espera como antes."""
    monkeypatch.setenv("FAKE_CLAUDE_ESPERA_MENSAJE", "5")
    monkeypatch.setenv("FAKE_CLAUDE_VERSION", version)
    monkeypatch.setenv("FAKE_CLAUDE_COMPACTANDO", compactando)
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def correr() -> tuple[dict, dict]:  # type: ignore[type-arg]
        r1 = await runner.start(sid, "uno")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        r2 = await runner.start(sid, "dos")
        d1 = (await asyncio.wait_for(runner.wait(r1), 10))["data"]
        return d1, (await asyncio.wait_for(runner.wait(r2), 10))["data"]

    d1, d2 = asyncio.run(correr())
    assert ("tokens" in d1) is corta  # solo un turno cortado trae su propio `result`
    assert d1["status"] == "done" and "error" not in d1 and "reanudar" not in d1
    assert d2["status"] == "done" and "Sobre «dos»: entendido." in _textos(d2)


def test_mensaje_tras_el_ultimo_paso_es_otro_turno_del_mismo_proceso(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si llega cuando Claude ya no va a usar más herramientas, `claude` cierra ese turno y abre
    otro con el mensaje: cada run se queda con sus tokens, sin contar dos veces."""
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def correr() -> tuple[dict, dict]:  # type: ignore[type-arg]
        r1 = await runner.start(sid, "uno")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        r2 = await runner.start(sid, "dos")
        d1 = (await asyncio.wait_for(runner.wait(r1), 10))["data"]
        d2 = (await asyncio.wait_for(runner.wait(r2), 10))["data"]
        return d1, d2

    d1, d2 = asyncio.run(correr())
    assert len(_llamadas(argv_log)) == 1
    assert (d1["status"], d1["result"]) == ("done", "Hola")
    assert (d2["status"], d2["result"]) == ("done", "Respuesta a «dos»")
    uno = {"input": 10, "output": 20, "cacheRead": 30, "cacheWrite": 40}
    assert d1["tokens"] == {"claude-sonnet-5-5": uno}
    assert d2["tokens"] == {"claude-sonnet-5-5": uno}  # 2 turnos acumulados menos el primero


def test_las_ordenes_no_entran_en_el_proceso(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«/compact» y los mensajes automáticos esperan en la cola, como antes."""
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "0.5")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def correr() -> list[dict]:  # type: ignore[type-arg]
        r1 = await runner.start(sid, "uno")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        r2 = await runner.start(sid, "/compact")
        r3 = await runner.start(sid, "continue", origen="reinicio")
        return [(await asyncio.wait_for(runner.wait(r), 10))["data"] for r in (r1, r2, r3)]

    runs = asyncio.run(correr())
    assert all("inyectado" not in r for r in runs)
    assert [c["stdin"] for c in _llamadas(argv_log)] == ["uno", "/compact", "continue"]


def test_si_claude_no_llega_a_leerlo_vuelve_a_la_cola(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "1")
    monkeypatch.setenv("FAKE_CLAUDE_IGNORA_STDIN", "1")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def correr() -> tuple[dict, dict]:  # type: ignore[type-arg]
        r1 = await runner.start(sid, "uno")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        r2 = await runner.start(sid, "dos")
        assert store.get("runs", r2)["data"]["inyectado"] is True  # type: ignore[index]
        d1 = (await asyncio.wait_for(runner.wait(r1), 10))["data"]
        d2 = (await asyncio.wait_for(runner.wait(r2), 10))["data"]
        return d1, d2

    d1, d2 = asyncio.run(correr())
    assert d1["status"] == "done" and "continuaEn" not in d1
    assert d2["status"] == "done" and "inyectado" not in d2
    assert [c["stdin"] for c in _llamadas(argv_log)] == ["uno", "dos"]


def test_parar_con_un_mensaje_dentro_para_los_dos(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "30")
    cfg.run_timeout_s = 60
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def parar() -> tuple[int, dict, dict]:  # type: ignore[type-arg]
        r1 = await runner.start(sid, "uno")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        r2 = await runner.start(sid, "dos")
        n = await runner.stop(sid)
        d1 = (await asyncio.wait_for(runner.wait(r1), 10))["data"]
        d2 = (await asyncio.wait_for(runner.wait(r2), 10))["data"]
        return n, d1, d2

    n, d1, d2 = asyncio.run(parar())
    assert n == 2
    assert (d1["status"], d2["status"]) == ("stopped", "stopped")
    assert len(_llamadas(argv_log)) == 1  # «dos» no se relanza en otro proceso
    assert not runner.busy(sid)


def test_argv_abre_stdin_en_stream_json(cfg: Config, tmp_path: Path) -> None:
    argv = _argv(cfg, tmp_path, resume=False)
    assert argv[argv.index("--input-format") + 1] == "stream-json"
    assert "--replay-user-messages" in argv
    regla = argv[argv.index("--append-system-prompt") + 1]
    assert "mientras trabajas" in regla


def test_el_mensaje_que_entra_a_mitad_tiene_su_propio_tope_de_tiempo(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Como si tuviera su propio proceso: el tope no es lo que le quedaba al run anterior."""
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "2")
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP_TURNO", "2")
    cfg.run_timeout_s = 3
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")

    async def correr() -> tuple[dict, dict]:  # type: ignore[type-arg]
        r1 = await runner.start(sid, "uno")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        r2 = await runner.start(sid, "dos")
        d1 = (await asyncio.wait_for(runner.wait(r1), 10))["data"]
        d2 = (await asyncio.wait_for(runner.wait(r2), 10))["data"]
        return d1, d2

    d1, d2 = asyncio.run(correr())
    assert d1["status"] == "done"
    assert d2["status"] == "done", d2.get("error")  # 4 s de proceso con un tope de 3 por run
    assert len(_llamadas(argv_log)) == 1


def test_el_tope_de_tiempo_sigue_cortando_un_run_solo(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "30")
    cfg.run_timeout_s = 1
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    run = asyncio.run(_correr(runner, sid))
    assert (run["status"], run["error"]) == ("failed", "tiempo agotado")


# --- sin plugin: Claude Code va con lo que tenga el usuario -------------------------


def test_argv_con_plugin_lo_pasa(cfg: Config, tmp_path: Path) -> None:
    argv = _argv(cfg, tmp_path, resume=False)
    assert argv[argv.index("--plugin-dir") + 1] == str(cfg.plugin_dir)


def _plugin_dirs(argv: list[str]) -> list[str]:
    return [argv[i + 1] for i, a in enumerate(argv) if a == "--plugin-dir"]


def test_argv_sin_plugin_solo_lleva_las_skills_de_la_bandeja(cfg: Config, tmp_path: Path) -> None:
    cfg.plugin_dir = None
    assert _plugin_dirs(_argv(cfg, tmp_path, resume=False)) == [str(SKILLS_PLUGIN)]
    assert (SKILLS_PLUGIN / ".claude-plugin" / "plugin.json").is_file()
    assert (SKILLS_PLUGIN / "skills" / "crear-plugin" / "SKILL.md").is_file()


def test_agente_para_sin_plugin_es_ninguno(cfg: Config) -> None:
    cfg.plugin_dir = None
    assert agente_para(cfg, "web-cto") is None


def test_agente_para_con_rol_que_el_plugin_no_tiene(cfg: Config) -> None:
    assert agente_para(cfg, "web-cmo") is None  # no hay agents/cmo.md


def test_conversacion_con_agente_de_un_plugin_quitado_se_reanuda_sin_el(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    """Si falla, quitar `plugin_dir` deja sin poder seguir toda conversación abierta con él:
    `claude` no arranca con un `--agent` que no encuentra."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Arreglo", None, "web-cto")
    assert asyncio.run(_correr(runner, sid))["status"] == "done"
    cfg.plugin_dir = None
    assert asyncio.run(_correr(runner, sid))["status"] == "done"
    antes, despues = (x["argv"] for x in _llamadas(argv_log))
    assert antes[antes.index("--agent") + 1] == "mi-plugin:cto"
    assert "--resume" in despues and "--agent" not in despues


@pytest.mark.parametrize("agente", [None, "otro:cto", "mi-plugin:cmo", "cto"])
def test_agente_vigente_solo_el_que_el_plugin_tiene(cfg: Config, agente: str | None) -> None:
    assert agente_vigente(cfg, "mi-plugin:cto") == "mi-plugin:cto"
    assert agente_vigente(cfg, agente) is None


def test_run_sin_plugin_ni_proyectos_extra_funciona(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    cfg.plugin_dir = None
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web-cos")
    run = asyncio.run(_correr(runner, sid))
    assert run["status"] == "done"
    assert "pluginFallback" not in run
    assert _plugin_dirs(_llamadas(argv_log)[0]["argv"]) == [str(SKILLS_PLUGIN)]


def test_los_logs_de_los_runs_no_pueden_ir_en_un_repo(cfg: Config, store: Store) -> None:
    cfg.runs_dir = cfg.scope("web").repo / "runs"
    with pytest.raises(ValueError, match="no pueden ir dentro"):
        Runner(store, cfg)


def test_el_runner_usa_los_datos_de_la_config_si_no_se_le_dan(cfg: Config, store: Store) -> None:
    assert Runner(store, cfg).data == cfg.data_dir


def test_tope_de_runs_simultaneos_el_cuarto_espera(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Con tope 3, cuatro sesiones lanzan a la vez y la cuarta espera su turno."""
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "0.6")
    cfg.max_runs_simultaneos = 3
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sids = [runner.new_session("web", f"s{i}", None, "web-cto") for i in range(4)]

    async def cuatro() -> tuple[list[dict], int, int]:  # type: ignore[type-arg]
        rids = [await runner.start(sid, "hola") for sid in sids]
        maximo = 0
        en_cola = 0
        while not all(store.get("runs", r)["data"]["status"] in ("done", "error") for r in rids):  # type: ignore[index]
            estados = [store.get("runs", r)["data"]["status"] for r in rids]  # type: ignore[index]
            maximo = max(maximo, estados.count("running"))
            if estados.count("running") == 3:
                en_cola = max(en_cola, estados.count("queued"))
            await asyncio.sleep(0.02)
        return [(await runner.wait(r))["data"] for r in rids], maximo, en_cola

    runs, maximo, en_cola = asyncio.run(cuatro())
    assert [r["status"] for r in runs] == ["done"] * 4
    assert maximo == 3  # nunca más de 3 a la vez…
    assert en_cola == 1  # …y el cuarto esperaba en cola
    ultimo = max(runs, key=lambda r: r["startedAt"])
    primeros = sorted(r["endedAt"] for r in runs)[0]
    assert ultimo["startedAt"] >= primeros  # empezó cuando salió el primero


def test_tope_de_runs_por_defecto_es_3_y_no_admite_menos_de_1() -> None:
    assert Config().max_runs_simultaneos == 3
    with pytest.raises(ValueError):
        Config(max_runs_simultaneos=0)


def test_parar_un_run_que_espera_plaza_lo_para_enseguida(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tope 1, A en marcha, B en cola; Esc sobre B lo deja `stopped` sin esperar a A."""
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "2")
    cfg.max_runs_simultaneos = 1
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sa = runner.new_session("web", "a", None, "web-cto")
    sb = runner.new_session("web", "b", None, "web-cto")

    async def flujo() -> tuple[str, float, str, str]:
        ra = await runner.start(sa, "hola")
        rb = await runner.start(sb, "hola")
        while store.get("runs", ra)["data"]["status"] != "running":  # type: ignore[index]
            await asyncio.sleep(0.02)
        assert store.get("runs", rb)["data"]["status"] == "queued"  # type: ignore[index]
        t0 = time.monotonic()
        assert await runner.stop(sb) == 1
        doc_b = await asyncio.wait_for(runner.wait(rb), 1)
        tardo = time.monotonic() - t0
        estado_a = store.get("runs", ra)["data"]["status"]  # type: ignore[index]
        await runner.stop(sa)
        await runner.wait(ra)
        return doc_b["data"]["status"], tardo, estado_a, runner._plazas_en_uso  # type: ignore[return-value]

    estado_b, tardo, estado_a, en_uso = asyncio.run(flujo())
    assert estado_b == "stopped"
    assert tardo < 1  # no esperó a que A acabara (2 s)
    assert estado_a == "running"  # A sigue a lo suyo
    assert en_uso in (0, 1)


def test_el_run_que_espera_plaza_dice_cuantos_hay_en_marcha(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """La espera por el tope se explica (run, evento y hilo)."""
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "1")
    cfg.max_runs_simultaneos = 1
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sa = runner.new_session("web", "a", None, "web-cto")
    sb = runner.new_session("web", "b", None, "web-cto")

    async def flujo() -> tuple[dict, list[dict], list[dict]]:  # type: ignore[type-arg]
        ra = await runner.start(sa, "hola")
        while store.get("runs", ra)["data"]["status"] != "running":  # type: ignore[index]
            await asyncio.sleep(0.02)
        rb = await runner.start(sb, "hola")
        await asyncio.sleep(0.2)
        doc = store.get("runs", rb)["data"]  # type: ignore[index]
        assert runner.esperando_plaza == {sb}  # la lista del chat la pone en «Trabajando»
        eventos = list(runner._en_curso.get(sb, []))
        mensajes = hilo.mensajes(store.query("runs", [("session", "==", sb)]))
        await runner.wait(ra)
        await runner.wait(rb)
        assert runner.esperando_plaza == set()
        return doc, eventos, mensajes

    doc, eventos, mensajes = asyncio.run(flujo())
    assert doc["status"] == "queued"
    assert doc["esperaPlaza"] == {"enMarcha": 1, "tope": 1}
    assert {"type": "cola", "run": mensajes[0]["run"], "enMarcha": 1, "tope": 1} in eventos
    assert mensajes[0]["esperaPlaza"] == {"enMarcha": 1, "tope": 1}


def test_el_tope_de_runs_lo_puede_mover_una_extension_en_caliente(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`Extension.tope_runs` cambia el tope sin reiniciar; los que esperaban entran
    cuando sube (sin que nadie suelte una plaza) y `esperaPlaza.tope` dice el vigente."""
    from bandeja.extensiones import Extension, Registro
    from bandeja.runner import _Plazas

    monkeypatch.setattr(_Plazas, "REVISION_S", 0.05)
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "1.5")
    cfg.max_runs_simultaneos = 1
    tope = {"v": 1}
    reg = Registro([Extension(nombre="t", tope_runs=lambda _st, base: max(base, tope["v"]))])
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE, registro=reg)
    sa = runner.new_session("web", "a", None, "web-cto")
    sb = runner.new_session("web", "b", None, "web-cto")

    async def flujo() -> tuple[str, dict]:  # type: ignore[type-arg]
        ra = await runner.start(sa, "hola")
        rb = await runner.start(sb, "hola")
        while store.get("runs", ra)["data"]["status"] != "running":  # type: ignore[index]
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.2)
        assert store.get("runs", rb)["data"]["status"] == "queued"  # type: ignore[index]
        espera = store.get("runs", rb)["data"]["esperaPlaza"]  # type: ignore[index]
        tope["v"] = 2  # el usuario sube el máximo
        for _ in range(100):
            if store.get("runs", rb)["data"]["status"] == "running":  # type: ignore[index]
                break
            await asyncio.sleep(0.02)
        estado_b = store.get("runs", rb)["data"]["status"]  # type: ignore[index]
        estado_a = store.get("runs", ra)["data"]["status"]  # type: ignore[index]
        await runner.wait(ra)
        await runner.wait(rb)
        return f"{estado_a}/{estado_b}", espera

    estados, espera = asyncio.run(flujo())
    assert estados == "running/running"  # B entró con A todavía en marcha
    assert espera == {"enMarcha": 1, "tope": 1}


def test_tope_runs_de_una_extension_que_falla_no_baja_el_tope() -> None:
    from bandeja.extensiones import Extension, Registro

    def rota(_st: Store, _base: int) -> int:
        raise RuntimeError("x")

    reg = Registro([Extension(nombre="t", tope_runs=rota)])
    assert reg.tope_runs(None, 5) == 5  # type: ignore[arg-type]
    assert Registro().tope_runs(None, 3) == 3  # type: ignore[arg-type]


def test_plazas_cancelar_al_que_espera_no_pierde_ni_regala_plazas() -> None:
    from bandeja.runner import _Plazas

    async def flujo() -> tuple[int, int]:
        p = _Plazas(lambda: 1)
        assert await p.acquire()
        espera = asyncio.ensure_future(p.acquire())
        await asyncio.sleep(0.01)
        espera.cancel()
        await asyncio.gather(espera, return_exceptions=True)
        p.release()
        assert not p.locked()  # nadie se quedó con la plaza
        assert await p.acquire()
        return p._usadas, len(p._esperan)

    assert asyncio.run(flujo()) == (1, 0)


def test_un_run_no_se_lanza_sin_config_efectiva_si_hay_extensiones(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    """Sin la config efectiva, `bandeja tablero` del run fallaría abierto; no arranca."""
    cfg.extensiones = ["ext_de_prueba:cerrada"]
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    runner.runs_dir.parent.mkdir(parents=True, exist_ok=True)
    (runner.runs_dir.parent / nombre_efectiva(cfg.data_dir)).mkdir()  # no se puede escribir encima
    sid = runner.new_session("web", "a", None, "web-cto")

    async def flujo() -> dict:  # type: ignore[type-arg]
        rid = await runner.start(sid, "hola")
        return (await runner.wait(rid))["data"]  # type: ignore[no-any-return]

    run = asyncio.run(flujo())
    assert run["status"] == "failed"
    assert "config efectiva" in run["error"]
    assert not argv_log.exists()  # claude no llegó a lanzarse


# --- sesiones base: la tercera conversación igual nace copiando una preparada ---


def test_tercera_sesion_copia_la_base_sin_sumar_sus_tokens(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = Runner(store, cfg.model_copy(update={"sesion_base": True}), tmp_path, claude_bin=FAKE)
    assert runner.bases is not None

    async def tres(n: int = 3) -> list[dict]:  # type: ignore[type-arg]
        runs = []
        for _ in range(n):
            runs.append(await _correr(runner, runner.new_session("web", "x", None, "web-cto")))
            await runner.bases.esperar()  # type: ignore[union-attr]
        return runs

    primero, segundo, tercero = asyncio.run(tres())
    llamadas = _llamadas(argv_log)
    assert [r.get("copiaDe") for r in (primero, segundo)] == [None, None]
    # La base se crea mientras corre el segundo: su sitio en el registro no es fijo.
    base = next(c for c in llamadas if c["env"].get("BANDEJA_COPIA") == "base")
    copia = next(c["argv"] for c in llamadas if "--fork-session" in c["argv"])
    sid_base = base["argv"][base["argv"].index("--session-id") + 1]
    assert tercero["copiaDe"] == sid_base == copia[copia.index("--resume") + 1]
    assert base["env"]["BANDEJA_SESSION"] == sid_base
    assert tercero["tokens"] == primero["tokens"]  # lo heredado de la base no se cuenta

    monkeypatch.setenv("FAKE_CLAUDE_FAIL", "1")  # una copia que falla descarta su base
    cuarto, quinto = asyncio.run(tres(2))
    assert cuarto["copiaDe"] == sid_base and quinto.get("copiaDe") != sid_base


def test_base_caducada_u_olvidada_no_se_copia(tmp_path: Path) -> None:
    ahora = [0.0]
    bases = Bases(reloj=lambda: ahora[0])
    argv = [str(FAKE), "-p", "--session-id", "s1"]

    async def lanzar() -> str | None:
        # Con `PATH`: el `claude` falso es un script que busca `python3` en él.
        base = bases.preparar(argv, "s1", str(tmp_path), dict(os.environ))[2]
        await bases.esperar()
        return base.sesion if base else None

    async def guion() -> None:
        assert await lanzar() is None
        assert await lanzar() is None  # se repite: deja una base hecha
        primera = await lanzar()
        assert primera
        bases.olvidar(primera)  # una copia suya falló
        assert await lanzar() is None
        assert await lanzar()
        ahora[0] += VIDA_S
        assert await lanzar() is None

    asyncio.run(guion())


def test_parar_el_segundo_turno_de_una_copia_cuenta_como_en_una_sesion_normal(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lo heredado de la base está en lo ya repartido pero nunca en lo visto en el directo: si no
    se descuenta de lo primero, el turno parado vuelve a sumar el anterior."""
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "1")
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP_TURNO", "30")
    cfg.run_timeout_s = 60
    runner = Runner(store, cfg.model_copy(update={"sesion_base": True}), tmp_path, claude_bin=FAKE)
    assert runner.bases is not None

    async def parar_segundo() -> tuple[str | None, dict]:  # type: ignore[type-arg]
        sid = runner.new_session("web", "x", None, "web-cto")
        r1 = await runner.start(sid, "uno")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        r2 = await runner.start(sid, "dos")
        d1 = (await asyncio.wait_for(runner.wait(r1), 10))["data"]
        await runner.stop(sid)
        d2 = (await asyncio.wait_for(runner.wait(r2), 10))["data"]
        await runner.bases.esperar()  # type: ignore[union-attr]
        return d1.get("copiaDe"), d2

    async def tres() -> list[tuple[str | None, dict]]:  # type: ignore[type-arg]
        return [await parar_segundo() for _ in range(3)]

    (de_normal, normal), _, (de_copia, copia) = asyncio.run(tres())
    assert de_normal is None and de_copia
    assert copia["status"] == "stopped"
    assert copia["tokens"] == normal["tokens"]


_UN_TURNO = {"input": 10, "output": 20, "cacheRead": 30, "cacheWrite": 40}


def test_cada_turno_retomado_guarda_solo_lo_suyo(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    """Con `--resume`, el `result` trae también los turnos anteriores de la conversación."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    a = asyncio.run(_correr(runner, sid))
    b = asyncio.run(_correr(runner, sid))
    c = asyncio.run(_correr(runner, sid))
    assert [r["tokens"]["claude-sonnet-5-5"] for r in (a, b, c)] == [_UN_TURNO] * 3
    assert c["tokensAcumulados"]["claude-sonnet-5-5"]["output"] == 60


def test_una_conversacion_con_runs_de_antes_tambien_descuenta(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    """Los runs guardados antes no tienen `tokensAcumulados`: se deduce de sus `tokens`."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    asyncio.run(_correr(runner, sid))
    viejo = store.query("runs", [("session", "==", sid)])[0]
    store.update("runs", viejo["id"], {"tokensAcumulados": {"__delete__": True}}, viejo["version"])
    b = asyncio.run(_correr(runner, sid))
    assert b["tokens"]["claude-sonnet-5-5"] == _UN_TURNO


def test_si_claude_no_recupera_lo_anterior_no_se_resta(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    asyncio.run(_correr(runner, sid))
    asyncio.run(_correr(runner, sid))
    for guardado in tmp_path.rglob("fake-claude-*.turnos"):
        guardado.unlink()
    c = asyncio.run(_correr(runner, sid))
    assert c["tokens"]["claude-sonnet-5-5"] == _UN_TURNO


def test_si_claude_retoma_desde_un_turno_anterior_se_resta_aquel(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    """Si el último proceso no guardó su total, `--resume` parte del de uno anterior."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    for _ in range(3):
        asyncio.run(_correr(runner, sid))
    for guardado in tmp_path.rglob("fake-claude-*.turnos"):
        guardado.write_text("1")
    d = asyncio.run(_correr(runner, sid))
    assert d["tokens"]["claude-sonnet-5-5"] == _UN_TURNO


def test_tras_un_turno_cortado_el_siguiente_resta_lo_que_claude_guardo(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Un turno cortado sin mensajes completos no entra en el acumulado de `claude`."""
    cfg.run_timeout_s = 60
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "x", None, "web-cto")
    asyncio.run(_correr(runner, sid))

    async def cortar() -> dict:  # type: ignore[type-arg]
        rid = await runner.start(sid, "dos")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        await runner.stop(sid)
        return (await asyncio.wait_for(runner.wait(rid), 10))["data"]

    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "30")
    parado = asyncio.run(cortar())
    assert parado["tokensParciales"] is True
    assert parado["tokens"]["claude-sonnet-5-5"]["cacheRead"] == 100  # nada de antes que restar
    monkeypatch.delenv("FAKE_CLAUDE_SLEEP")
    c = asyncio.run(_correr(runner, sid))
    assert c["tokens"]["claude-sonnet-5-5"] == _UN_TURNO


def test_uso_solo_da_por_completos_los_mensajes_con_su_delta() -> None:
    uso = Uso()
    uso.abre({"id": "m1", "model": "m", "usage": {"input_tokens": 2}})
    uso.delta({"output_tokens": 7})
    uso.abre({"id": "m2", "model": "m", "usage": {"input_tokens": 3}})
    assert uso.tokens()["m"]["input"] == 5
    assert uso.tokens(completos=True)["m"] == {
        "input": 2,
        "output": 7,
        "cacheRead": 0,
        "cacheWrite": 0,
    }


@pytest.mark.parametrize("parada", [False, True], ids=["con_result", "primer_turno_parado"])
def test_una_copia_retomada_no_repite_lo_heredado_de_la_base(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
    parada: bool,
) -> None:
    cfg.run_timeout_s = 60
    runner = Runner(store, cfg.model_copy(update={"sesion_base": True}), tmp_path, claude_bin=FAKE)
    assert runner.bases is not None

    async def guion() -> tuple[dict, dict]:  # type: ignore[type-arg]
        for _ in range(2):  # el segundo igual deja la base hecha
            await _correr(runner, runner.new_session("web", "x", None, "web-cto"))
        await runner.bases.esperar()  # type: ignore[union-attr]
        sid = runner.new_session("web", "x", None, "web-cto")
        if parada:
            monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "30")
            rid = await runner.start(sid, "uno")
            await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
            await runner.stop(sid)
            primero = (await asyncio.wait_for(runner.wait(rid), 10))["data"]
            monkeypatch.delenv("FAKE_CLAUDE_SLEEP")
        else:
            primero = await _correr(runner, sid)
        return primero, await _correr(runner, sid)

    primero, segundo = asyncio.run(guion())
    assert primero["copiaDe"] and primero.get("tokensParciales", False) is parada
    heredado = primero["tokensBase"]["claude-sonnet-5-5"]
    assert heredado == _UN_TURNO
    guardado = primero["tokensAcumulados"]["claude-sonnet-5-5"]
    assert all(guardado[k] >= heredado[k] for k in heredado)
    assert segundo["tokensBase"] == primero["tokensAcumulados"]
    if not parada:  # el falso no suma en su total los mensajes del turno parado
        assert segundo["tokens"]["claude-sonnet-5-5"] == _UN_TURNO


def test_una_copia_matada_en_su_primer_turno_no_deja_nada_heredado(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con SIGKILL, `claude` no guarda nada con el id de la copia: al retomarla no hay que restar."""
    cfg.run_timeout_s = 60
    runner = Runner(store, cfg.model_copy(update={"sesion_base": True}), tmp_path, claude_bin=FAKE)
    assert runner.bases is not None

    async def guion() -> tuple[dict, dict]:  # type: ignore[type-arg]
        for _ in range(2):
            await _correr(runner, runner.new_session("web", "x", None, "web-cto"))
        await runner.bases.esperar()  # type: ignore[union-attr]
        sid = runner.new_session("web", "x", None, "web-cto")
        monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "30")
        monkeypatch.setenv("FAKE_CLAUDE_IGNORE_TERM", "1")
        rid = await runner.start(sid, "uno")
        await asyncio.wait_for(_hasta_el_directo(runner, sid), 10)
        await runner.stop(sid)
        primero = (await asyncio.wait_for(runner.wait(rid), 20))["data"]
        monkeypatch.delenv("FAKE_CLAUDE_SLEEP")
        return primero, await _correr(runner, sid)

    primero, segundo = asyncio.run(guion())
    assert primero["copiaDe"] and primero["tokensAcumulados"] == {}
    assert "tokensBase" not in segundo
    assert segundo["tokens"]["claude-sonnet-5-5"] == _UN_TURNO


def test_en_la_carpeta_de_plugins_no_se_piden_ramas(
    cfg: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import bandeja.runner as mod

    monkeypatch.setattr(mod.proyectos, "carpeta_plugins", lambda: tmp_path / "plugins")
    argv = argv_claude(
        session_id="s",
        resume=False,
        model="sonnet",
        agent=None,
        cfg=cfg,
        data=tmp_path / "datos",
        repo=tmp_path / "plugins",
    )
    regla = argv[argv.index("--append-system-prompt") + 1]
    assert regla.startswith(mod.REGLA_CARPETA_PLUGINS) and mod.REGLA_RAMA not in regla


def test_un_run_con_dos_preguntas_las_deja_pendientes_y_contestar_una_deja_la_otra(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """La sesión guarda todas las preguntas sin contestar (la última en `tool`, las demás
    en `tambien`); una respuesta a una deja las otras, y cualquier otro mensaje las cierra."""
    monkeypatch.setenv("FAKE_CLAUDE_PREGUNTA", "3")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")
    asyncio.run(_correr(runner, sid, "elige un color"))
    sesion = store.get("sessions", sid)
    assert sesion is not None
    pend = sesion["data"]["preguntaPendiente"]
    assert pend["tool"] == "toolu_q3" and pend["tambien"] == ["toolu_q1", "toolu_q2"]
    monkeypatch.delenv("FAKE_CLAUDE_PREGUNTA")

    async def contestar() -> None:  # contesta solo la 3.ª
        await runner.wait(await runner.start(sid, "uno", responde_a="toolu_q3", respuestas=[]))

    asyncio.run(contestar())
    pend = (store.get("sessions", sid) or {"data": {}})["data"]["preguntaPendiente"]
    assert pend["tool"] == "toolu_q2" and pend["tambien"] == ["toolu_q1"]
    sesion = store.get("sessions", sid)
    assert sesion is not None and not runner._frena_la_espera(sesion["data"])  # cortado, seguiría

    async def seguir() -> None:  # reanudarse sola no borra las que quedan
        await runner.wait(await runner.start(sid, "continue", origen="reinicio"))

    asyncio.run(seguir())
    sesion = store.get("sessions", sid)
    assert sesion is not None and sesion["data"]["preguntaPendiente"] == pend
    assert not runner._frena_la_espera(sesion["data"])  # otro corte seguido, también sigue
    asyncio.run(_correr(runner, sid, "otra cosa"))  # un mensaje sin respondeA las cierra todas
    sesion = store.get("sessions", sid)
    assert sesion is not None and "preguntaPendiente" not in sesion["data"]


def test_la_pendiente_antigua_sigue_en_el_feed_cuando_el_run_siguiente_pregunta_otra_cosa(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Se contesta una de dos, el run de la respuesta hace otra pregunta y la que
    quedaba no se pierde; cada una se lee de su run."""
    monkeypatch.setenv("FAKE_CLAUDE_PREGUNTA", "2")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")
    asyncio.run(_correr(runner, sid, "elige un color"))
    monkeypatch.setenv("FAKE_CLAUDE_PREGUNTA", "1")

    async def contestar() -> None:  # contesta la 1.ª; la respuesta vuelve a preguntar (toolu_q1)
        await runner.wait(await runner.start(sid, "elige", responde_a="toolu_q1", respuestas=[]))

    asyncio.run(contestar())
    cartas = preguntas_chat(store, None)
    assert [c["id"] for c in cartas] == ["toolu_q2", "toolu_q1"]
    assert cartas[0]["run"] != cartas[1]["run"]
    runner._pregunta_contestada(sid, {"toolu_q1"})  # al contestar la nueva, la antigua sigue
    assert [(c["id"], c["run"]) for c in preguntas_chat(store, None)] == [
        ("toolu_q2", cartas[0]["run"])
    ]


@pytest.mark.parametrize("despues", ["otra_respuesta", "sigue_sola", "doble", "mensaje"])
def test_la_pregunta_nueva_no_se_pierde_si_despues_solo_se_contesta_otra(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
    despues: str,
) -> None:
    """Se contesta una pendiente y, mientras corre, otra: lo que pregunte el primer turno sigue
    esperando. Solo un mensaje suelto del usuario lo cierra, como en el chat."""
    monkeypatch.setenv("FAKE_CLAUDE_PREGUNTA", "2")
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")
    asyncio.run(_correr(runner, sid, "elige un color"))
    monkeypatch.setenv("FAKE_CLAUDE_PREGUNTA", "1")
    monkeypatch.setenv("FAKE_CLAUDE_PREGUNTA_ID", "toolu_nueva")  # solo pregunta quien dice «elige»
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "0.5")

    async def contestar() -> None:
        primero = await runner.start(sid, "elige", responde_a="toolu_q1", respuestas=[])
        if despues == "sigue_sola":
            segundo = await runner.start(sid, "sigue", origen="reanudar-auto")
        elif despues == "mensaje":
            segundo = await runner.start(sid, "olvídalo")
        else:  # «doble»: la misma, desde otro dispositivo, cuando ya no esperaba
            otra = "toolu_q2" if despues == "otra_respuesta" else "toolu_q1"
            segundo = await runner.start(sid, "b", responde_a=otra, respuestas=[])
        await runner.wait(primero)
        await runner.wait(segundo)

    asyncio.run(contestar())
    quedan = {c["id"] for c in preguntas_chat(store, None)}
    esperado = {
        "otra_respuesta": {"toolu_nueva1"},  # la que hizo el primer turno
        "sigue_sola": {"toolu_q2", "toolu_nueva1"},
        "doble": {"toolu_q2", "toolu_nueva1"},
        "mensaje": set(),
    }
    assert quedan == esperado[despues]


def test_cada_turno_guarda_antes_y_despues(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import bandeja.runner as mod

    vistas: list[tuple[str, str]] = []
    monkeypatch.setattr(
        mod.versiones, "foto_de_turno", lambda _cfg, scope, tipo: vistas.append((scope, tipo))
    )

    async def turno() -> None:
        runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
        sid = runner.new_session("web", "x", None, "web-cto")
        await _correr(runner, sid)
        await runner._workers[sid]

    asyncio.run(turno())
    assert vistas == [("web", "antes"), ("web", "turno")]


@pytest.mark.parametrize(
    ("ordenes", "regla"),
    [
        ([], "REGLA_SIN_GIT"),
        ([["init", "-q"]], "REGLA_SIN_REMOTO"),
        ([["init", "-q"], ["remote", "add", "origin", "https://example.com/r.git"]], "REGLA_RAMA"),
    ],
)
def test_la_regla_de_la_rama_depende_de_si_hay_git_y_remoto(
    cfg: Config, tmp_path: Path, ordenes: list[list[str]], regla: str
) -> None:
    import bandeja.runner as mod

    repo = tmp_path / "proyecto"
    repo.mkdir()
    for orden in ordenes:
        subprocess.run(["git", "-C", str(repo), *orden], check=True)
    argv = argv_claude(
        session_id="s",
        resume=False,
        model="sonnet",
        agent=None,
        cfg=cfg,
        data=tmp_path / "datos",
        repo=repo,
    )
    puesta = argv[argv.index("--append-system-prompt") + 1]
    assert puesta.startswith(getattr(mod, regla))


def test_dos_cartas_contestadas_antes_de_arrancar_van_una_detras_de_otra(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    """Si las dos siguen al mismo turno, lo que enseñe la primera se pierde del Feed."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Logo", None, "web-cos")

    async def turnos() -> list[str]:
        cero = await runner.start(sid, "hola")
        await runner.wait(cero)
        uno = await runner.start(sid, "Azul", responde_a="toolu_1")
        dos = await runner.start(sid, "Verde", responde_a="toolu_2")
        await runner.wait(uno)
        await runner.wait(dos)
        return [cero, uno, dos]

    cero, uno, dos = asyncio.run(turnos())
    tras = [(store.get("runs", r) or {})["data"].get("tras") for r in (uno, dos)]
    assert tras == [cero, uno]
