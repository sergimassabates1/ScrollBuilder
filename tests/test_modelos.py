"""Modelo por tipo de tarea: config, tipo de cada run y que se aplique."""

import asyncio
import json
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import modelos
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.runner import REGLA_ENTREGA, REGLA_RAMA, Runner
from bandeja.store import Store, VersionConflict

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")
PASS = "una-contraseña-larga"


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


@pytest.fixture(autouse=True)
def _tipos_de_extension() -> Iterator[None]:
    """Los tipos de skill y de agente son globales (una extensión los registra al cargarse): cada
    test parte de cero y los deja como estaban."""
    skills, agentes = dict(modelos.SKILL_TIPO), dict(modelos.AGENTE_TIPO)
    yield
    modelos.SKILL_TIPO.clear()
    modelos.SKILL_TIPO.update(skills)
    modelos.AGENTE_TIPO.clear()
    modelos.AGENTE_TIPO.update(agentes)


# --- configuración --------------------------------------------------------------------------------


def test_los_siete_tipos_con_la_propuesta_inicial() -> None:
    assert modelos.POR_DEFECTO == {
        "codigo": "sonnet",
        "resumen": "haiku",
        "investigacion_intensiva": "sonnet",
        "investigacion_ligera": "haiku",
        "codigo_ligero": "sonnet",
        "supervision": "opus",
        "conversacion": "opus",
    }
    assert set(modelos.MODELOS) == {"haiku", "sonnet", "opus", "fable"}


def test_sin_config_vale_la_propuesta(store: Store) -> None:
    assert modelos.leer(store) == {
        "porDefecto": modelos.POR_DEFECTO,
        "proyectos": {},
        "cadenas": modelos.PROPUESTA_CADENAS,
        "cadenasGuardadas": {},
        "cadenasPropias": [],
        "respaldo": {},
        "historial": [],
        "version": 0,
    }
    assert modelos.modelo_de_tipo(store, "resumen") == "haiku"


def test_guardar_cambia_un_tipo_y_sube_la_version(store: Store) -> None:
    doc = modelos.guardar(store, {"resumen": "sonnet", "supervision": "fable"}, if_version=0)
    assert doc["version"] == 1
    assert modelos.modelo_de_tipo(store, "resumen") == "sonnet"
    assert modelos.modelo_de_tipo(store, "supervision") == "fable"
    assert modelos.modelo_de_tipo(store, "codigo") == "sonnet"  # lo no tocado sigue igual


def test_guardar_rechaza_lo_que_no_vale(store: Store) -> None:
    for malo in ({"inventado": "opus"}, {"resumen": "gpt"}, {}, {"resumen": 3}):
        with pytest.raises(ValueError):
            modelos.guardar(store, malo, if_version=0)
    assert store.get("config", "modelos") is None


def test_guardar_con_version_vieja_es_conflicto(store: Store) -> None:
    modelos.guardar(store, {"resumen": "opus"}, if_version=0)
    with pytest.raises(VersionConflict):
        modelos.guardar(store, {"resumen": "haiku"}, if_version=0)


def test_un_valor_guardado_roto_cae_a_la_propuesta(store: Store) -> None:
    store.set("config", "modelos", {"porDefecto": {"resumen": "gpt", "codigo": "opus"}}, None)
    assert modelos.modelo_de_tipo(store, "resumen") == "haiku"
    assert modelos.modelo_de_tipo(store, "codigo") == "opus"


def test_la_sobrescritura_por_proyecto_se_lee_y_se_conserva(store: Store) -> None:
    """Preparado para la sobrescritura por proyecto: nadie la escribe aquí, pero si está, manda y no se pierde."""
    store.set(
        "config",
        "modelos",
        {"porDefecto": {}, "proyectos": {"web": {"codigo": "opus", "resumen": "gpt"}}},
        None,
    )
    assert modelos.modelo_de_tipo(store, "codigo", "web") == "opus"
    assert modelos.modelo_de_tipo(store, "codigo", "docs") == "sonnet"
    assert modelos.modelo_de_tipo(store, "resumen", "web") == "haiku"  # el valor roto no vale
    modelos.guardar(store, {"codigo": "haiku"}, if_version=1)
    assert modelos.leer(store)["proyectos"] == {"web": {"codigo": "opus", "resumen": "gpt"}}


# --- el tipo de cada cosa -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tarea", "tamano", "esperado"),
    [
        ({"kind": "build"}, None, "codigo"),
        ({"kind": "task"}, None, "codigo"),
        ({"kind": "research"}, "M", "investigacion_intensiva"),
        ({"kind": "research"}, "S", "investigacion_ligera"),
        ({"kind": "build"}, "S", "codigo_ligero"),  # El código pequeño puede ir a Go
        ({"kind": "task"}, "S", "codigo_ligero"),
        ({"kind": "build"}, "M", "codigo"),
        ({"kind": "build"}, "L", "codigo"),
        ({"kind": "review"}, "S", "supervision"),  # solo el código se aligera por tamaño
        ({"kind": "build", "labels": ["tipo:codigo_ligero"]}, "M", "codigo_ligero"),
        ({"kind": "build", "labels": ["tipo:codigo"]}, "S", "codigo"),  # la etiqueta manda
        ({"kind": "review"}, None, "supervision"),
        ({"kind": "decision"}, None, "supervision"),
        ({"kind": "plan-epic"}, None, "investigacion_intensiva"),
        ({"kind": "nuevo-kind"}, None, "codigo"),
        ({}, None, "codigo"),
        ({"kind": "build", "labels": ["Bandeja", "tipo:resumen"]}, None, "resumen"),
        ({"kind": "build", "labels": ["TIPO:Supervision"]}, None, "supervision"),
        ({"kind": "build", "labels": ["tipo:inventado"]}, None, "codigo"),
    ],
)
def test_tipo_de_tarea(tarea: dict[str, Any], tamano: str | None, esperado: str) -> None:
    assert modelos.tipo_de_tarea(tarea, tamano) == esperado


def test_tipo_de_prompt_sin_skills_registradas_es_none() -> None:
    assert modelos.SKILL_TIPO == {}  # de serie no hay ninguna: las aportan las extensiones
    assert modelos.tipo_de_prompt("/cos-reporte-diario 2026-11-30") is None
    assert modelos.tipo_de_prompt("hola") is None


def test_tipo_de_prompt_con_skills_registradas() -> None:
    modelos.registrar_tipos_skill(
        {"resumen-diario": "investigacion_intensiva", "revisar": "supervision"}
    )
    assert modelos.tipo_de_prompt("/resumen-diario 2026-11-30") == "investigacion_intensiva"
    assert modelos.tipo_de_prompt("/mi-plugin:revisar DEMO-12") == "supervision"  # con su plugin
    assert modelos.tipo_de_prompt("/otra-cosa") is None
    assert modelos.tipo_de_prompt("hola /resumen-diario") is None


def test_registrar_un_tipo_que_no_existe_falla_y_no_deja_nada() -> None:
    with pytest.raises(ValueError, match="inventado"):
        modelos.registrar_tipos_skill({"x": "inventado"})
    with pytest.raises(ValueError, match="inventado"):
        modelos.registrar_tipos_agente({"y": "inventado"})
    assert modelos.SKILL_TIPO == {} and modelos.AGENTE_TIPO == {}


def test_tipo_de_sesion_sin_tarea_es_conversacion(store: Store) -> None:
    assert modelos.tipo_de_sesion(store, None) == "conversacion"
    store.set("tasks", "PRA-1", {"kind": "research"}, None)
    assert modelos.tipo_de_sesion(store, "PRA-1") == "investigacion_intensiva"
    assert modelos.tipo_de_sesion(store, "PRA-404") == "conversacion"


def test_tipo_de_run_manda_el_prompt_y_luego_la_sesion() -> None:
    modelos.registrar_tipos_skill({"revisar-entrega": "supervision"})
    assert modelos.tipo_de_run({"tipo": "codigo"}, "/revisar-entrega X-1") == "supervision"
    assert modelos.tipo_de_run({"tipo": "codigo"}, "arregla esto") == "codigo"
    assert modelos.tipo_de_run({}, "hola") == "conversacion"
    assert modelos.tipo_de_run({"tipo": "raro"}, "hola") == "conversacion"


# --- el plugin de ejecución y la regla ------------------------------------------------------------


def _plugin(tmp_path: Path) -> Path:
    h = tmp_path / "plugin-origen"
    (h / "agents").mkdir(parents=True)
    (h / "skills").mkdir()
    (h / ".claude-plugin").mkdir()
    (h / ".claude-plugin" / "plugin.json").write_text('{"name": "mi-plugin"}')
    (h / "agents" / "ayudante.md").write_text("---\nname: ayudante\nmodel: sonnet\n---\ncuerpo\n")
    (h / "agents" / "cto.md").write_text("---\nname: cto\nmodel: opus\n---\ncuerpo\n")
    (h / "agents" / "otro.md").write_text("---\nname: otro\n---\ncuerpo\n")  # sin tipo
    modelos.registrar_tipos_agente({"ayudante": "resumen", "cto": "codigo"})
    return h


def test_con_modelo_cambia_o_anade_el_frontmatter() -> None:
    assert modelos.con_modelo("---\na: 1\nmodel: opus\n---\nx\n", "haiku") == (
        "---\na: 1\nmodel: haiku\n---\nx\n"
    )
    assert modelos.con_modelo("---\na: 1\n---\nx\n", "haiku") == "---\na: 1\nmodel: haiku\n---\nx\n"
    assert modelos.con_modelo("sin frontmatter", "haiku") == "sin frontmatter"


@pytest.mark.parametrize(
    ("tools", "la_gana"),
    [
        ("Read, Edit, Write, Bash, mcp__bandeja__preguntar", True),
        ("Read, Write, Bash", True),
        ("Read, Bash, Skill", False),  # revisa o evalúa: no escribe código
        ("Read, Edit", False),
        ("Edit, Bash, mcp__bandeja__cola", False),  # ya la tiene: no se repite
    ],
)
def test_quien_escribe_codigo_no_pierde_la_cola(
    store: Store, tmp_path: Path, tools: str, la_gana: bool
) -> None:
    h = _plugin(tmp_path)
    md = f"---\nname: cto\ntools: {tools}\nmodel: sonnet\n---\ntools: Bash, Edit\n"
    (h / "agents" / "cto.md").write_text(md)
    p = modelos.plugin_de_ejecucion(h, store, tmp_path / "plugin")
    cabecera, cuerpo = (p / "agents" / "cto.md").read_text().split("\n---\n")
    esperadas = f"{tools}, mcp__bandeja__cola" if la_gana else tools
    assert f"\ntools: {esperadas}\n" in cabecera
    assert cuerpo == "tools: Bash, Edit\n"  # solo la cabecera


def test_plugin_de_ejecucion_sigue_a_ajustes(store: Store, tmp_path: Path) -> None:
    h = _plugin(tmp_path)
    destino = tmp_path / "estado" / "plugin"
    p = modelos.plugin_de_ejecucion(h, store, destino)
    assert p == destino
    assert "model: haiku" in (p / "agents" / "ayudante.md").read_text()  # resumen → Haiku
    assert "model: sonnet" in (p / "agents" / "cto.md").read_text()  # código → Sonnet
    assert (p / "agents" / "otro.md").read_text() == (h / "agents" / "otro.md").read_text()
    assert (p / "skills").resolve() == (h / "skills").resolve()  # el resto, enlazado
    assert (p / ".claude-plugin" / "plugin.json").read_text() == '{"name": "mi-plugin"}'
    # El usuario cambia «resumen» a Sonnet: el siguiente run lo recoge; el plugin no se toca.
    modelos.guardar(store, {"resumen": "sonnet", "codigo": "fable"}, if_version=0)
    modelos.plugin_de_ejecucion(h, store, destino)
    assert "model: sonnet" in (destino / "agents" / "ayudante.md").read_text()
    assert "model: fable" in (destino / "agents" / "cto.md").read_text()
    assert "model: sonnet" in (h / "agents" / "ayudante.md").read_text()  # intacto
    assert "model: opus" in (h / "agents" / "cto.md").read_text()
    # Un agente que desaparece del plugin desaparece de la copia.
    (h / "agents" / "otro.md").unlink()
    modelos.plugin_de_ejecucion(h, store, destino)
    assert not (destino / "agents" / "otro.md").exists()


def test_sin_tipos_de_agente_registrados_los_agentes_quedan_como_vienen(
    store: Store, tmp_path: Path
) -> None:
    h = _plugin(tmp_path)
    modelos.AGENTE_TIPO.clear()
    p = modelos.plugin_de_ejecucion(h, store, tmp_path / "plugin")
    assert (p / "agents" / "cto.md").read_text() == (h / "agents" / "cto.md").read_text()
    assert modelos.modelo_de_agente(store, "cto") is None


def test_plugin_de_ejecucion_si_falla_devuelve_el_original(store: Store, tmp_path: Path) -> None:
    h = _plugin(tmp_path)
    ocupado = tmp_path / "fichero"
    ocupado.write_text("no es una carpeta")
    assert modelos.plugin_de_ejecucion(h, store, ocupado / "plugin") == h


def test_regla_para_la_sesion_principal(store: Store) -> None:
    regla = modelos.regla_modelos(store)
    assert "Resumen de textos (resumen): `haiku`" in regla
    assert "Supervisión y revisión (supervision): `opus`" in regla
    modelos.guardar(store, {"supervision": "fable"}, if_version=0)
    assert "(supervision): `fable`" in modelos.regla_modelos(store)


def test_los_ayudantes_registrados_llevan_el_modelo_de_su_tipo(store: Store) -> None:
    modelos.registrar_tipos_agente({"ayudante": "resumen", "coo": "investigacion_intensiva"})
    assert modelos.modelo_de_agente(store, "ayudante") == "haiku"
    assert modelos.modelo_de_agente(store, "coo") == "sonnet"
    assert modelos.modelo_de_agente(store, "no-registrado") is None


# --- el runner: el run guarda su tipo y corre con su modelo ---------------------------------------


@pytest.fixture
def cfg(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> Config:
    repo = tmp_path / "repo"
    repo.mkdir()
    return Config.model_validate(
        {
            "plugin_dir": str(_plugin(tmp_path)),
            "proyectos": {"web": {"repo": str(repo), "name": "Mi web"}},
            "run_timeout_s": 5,
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "opencode_claves": str(tmp_path / "cfg" / "opencode.json"),  # no las reales
            "runs_dir": str(tmp_path_factory.mktemp("estado") / "runs"),
        }
    )


@pytest.fixture
def argv_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    log = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(log))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-no")
    return log


def _argv(log: Path, i: int = -1) -> list[str]:
    return list(json.loads(log.read_text().splitlines()[i])["argv"])


def _opcion(argv: list[str], nombre: str) -> str:
    return argv[argv.index(nombre) + 1]


async def _correr(runner: Runner, sid: str, prompt: str) -> dict[str, Any]:
    rid = await runner.start(sid, prompt)
    return dict((await runner.wait(rid))["data"])


def test_un_resumen_corre_con_haiku_y_guarda_su_tipo(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    """Con «resumen» en Haiku, el run de resumen sale con Haiku."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Resumen", None, "web-cos")
    modelos.marcar_sesion(store, sid, "resumen")
    run = asyncio.run(_correr(runner, sid, "resume este texto"))
    assert run["tipo"] == "resumen"
    assert run["modelo"] == "haiku"
    argv = _argv(argv_log)
    assert _opcion(argv, "--model") == "haiku"
    plugin = Path(_opcion(argv, "--plugin-dir"))
    assert (
        plugin != cfg.plugin_dir
        and "model: haiku" in (plugin / "agents" / "ayudante.md").read_text()
    )
    assert "(resumen): `haiku`" in _opcion(argv, "--append-system-prompt")
    assert store.get("sessions", sid)["data"]["model"] == "haiku"  # type: ignore[index]


def test_una_skill_registrada_corre_con_el_modelo_de_su_tipo(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    modelos.registrar_tipos_skill({"reporte-diario": "investigacion_intensiva"})
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Reportes", None, "web-cos")
    run = asyncio.run(_correr(runner, sid, "/reporte-diario 2026-11-30"))
    assert (run["tipo"], run["modelo"]) == ("investigacion_intensiva", "sonnet")


def test_una_skill_registrada_como_investigacion_no_es_supervision(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    modelos.registrar_tipos_skill({"triaje": "investigacion_intensiva"})
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Triaje", None, "web-cos")
    run = asyncio.run(_correr(runner, sid, "/triaje web modo=on"))
    assert run["modelo"] == "sonnet"


def test_modelo_a_mano_por_la_api_se_respeta_en_el_siguiente_run(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    """PATCH /api/sesiones con `model` pone modelAuto=false."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web-cos")
    asyncio.run(_correr(runner, sid, "uno"))
    c = _cliente_api(tmp_path, store)
    csrf = _login(c)
    r = c.patch(f"/api/sesiones/{sid}", json={"model": "opus"}, headers={"x-csrf": csrf})
    assert r.status_code == 200 and r.json()["data"]["modelAuto"] is False
    run = asyncio.run(_correr(runner, sid, "dos"))
    assert run["modelo"] == "opus" and _opcion(_argv(argv_log), "--model") == "opus"


@pytest.mark.parametrize("scope", ["web", ""])
def test_claude_va_con_el_esfuerzo_del_modelo_que_contesta(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, scope: str
) -> None:
    """Si el esfuerzo de Opus se pegara a Sonnet, gastaría cuota que nadie pidió."""
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session(scope, "Charla", None, "", model="opus")
    runner._actualizar("sessions", sid, {"esfuerzo": {"opus": "high"}})
    asyncio.run(_correr(runner, sid, "uno"))
    assert _opcion(_argv(argv_log), "--effort") == "high"
    runner._actualizar("sessions", sid, {"model": "sonnet"})
    asyncio.run(_correr(runner, sid, "dos"))
    assert "--effort" not in _argv(argv_log)


def test_si_falla_el_plugin_el_run_lo_apunta(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(modelos, "plugin_de_ejecucion", lambda plugin, *_: plugin)
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web-cos")
    run = asyncio.run(_correr(runner, sid, "hola"))
    assert run["pluginFallback"] is True
    assert _opcion(_argv(argv_log), "--plugin-dir") == str(cfg.plugin_dir)


def test_una_conversacion_va_con_el_tipo_conversacion(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    modelos.guardar(store, {"conversacion": "opus"}, if_version=0)
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web-cos")
    run = asyncio.run(_correr(runner, sid, "hola"))
    assert (run["tipo"], run["modelo"]) == ("conversacion", "opus")
    assert _opcion(_argv(argv_log), "--model") == "opus"


def test_el_tipo_de_una_tarea_sale_de_su_kind(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    store.set("tasks", "PRA-9", {"kind": "build", "title": "x"}, None)
    store.set("tasks", "PRA-8", {"kind": "research", "title": "y"}, None)
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    codigo = runner.new_session("web", "c", "PRA-9", "web-cto")
    invest = runner.new_session("web", "i", "PRA-8", "web-cto")
    assert asyncio.run(_correr(runner, codigo, "haz esto"))["tipo"] == "codigo"
    assert asyncio.run(_correr(runner, invest, "busca esto"))["tipo"] == "investigacion_intensiva"


def test_un_cambio_en_ajustes_vale_en_la_siguiente_ejecucion_de_la_misma_sesion(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web-cos")
    asyncio.run(_correr(runner, sid, "uno"))
    modelos.guardar(store, {"conversacion": "haiku"}, if_version=0)
    asyncio.run(_correr(runner, sid, "dos"))
    assert [_opcion(_argv(argv_log, i), "--model") for i in (0, 1)] == ["opus", "haiku"]


def test_el_modelo_elegido_a_mano_en_el_chat_no_lo_pisa_ajustes(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web-cos", model="opus")
    modelos.guardar(store, {"conversacion": "haiku"}, if_version=0)
    run = asyncio.run(_correr(runner, sid, "hola"))
    assert run["modelo"] == "opus" and _opcion(_argv(argv_log), "--model") == "opus"


def test_sesiones_de_antes_sin_tipo_siguen_con_su_modelo(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Vieja", None, "web-cos")
    doc = store.get("sessions", sid)
    assert doc is not None
    store.update(
        "sessions", sid, {"modelAuto": {"__delete__": True}, "model": "opus"}, doc["version"]
    )
    modelos.guardar(store, {"conversacion": "haiku"}, if_version=0)
    asyncio.run(_correr(runner, sid, "hola"))
    assert _opcion(_argv(argv_log), "--model") == "opus"


# --- la API ---------------------------------------------------------------------------------------


def _cliente_api(tmp_path: Path, store: Store) -> TestClient:
    auth_path = tmp_path / "auth.json"
    crear_usuario(auth_path, "ana", PASS)
    cfg = Config.model_validate(
        {
            "hosts": ["testserver"],
            "proyectos": {"web": {"repo": str(tmp_path), "name": "Mi web"}},
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "visuales_dir": str(tmp_path / "visuales"),
        }
    )
    static = tmp_path / "web"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>Bandeja</title>")
    app = crear_app(store, None, Auth(auth_path), cfg, static_dir=static)  # type: ignore[arg-type]
    return TestClient(app, base_url="https://testserver")


@pytest.fixture
def c(tmp_path: Path, store: Store) -> TestClient:
    return _cliente_api(tmp_path, store)


def _login(c: TestClient) -> str:
    r = c.post("/login", json={"usuario": "ana", "password": PASS})
    return str(r.json()["csrf"])


def test_api_pide_sesion_y_csrf(c: TestClient) -> None:
    assert c.get("/api/modelos").status_code == 401
    _login(c)
    r = c.put("/api/modelos", json={"if_version": 0, "cambios": {"resumen": "opus"}})
    assert r.status_code == 403


def test_api_da_los_tipos_y_los_modelos(c: TestClient) -> None:
    _login(c)
    d = c.get("/api/modelos").json()
    assert [t["id"] for t in d["tipos"]] == list(modelos.TIPOS)
    assert all(t["nombre"] and t["ayuda"] for t in d["tipos"])
    assert [m["id"] for m in d["modelos"]] == ["haiku", "sonnet", "opus", "fable"]
    assert d["porDefecto"] == modelos.POR_DEFECTO and d["propuesta"] == modelos.POR_DEFECTO
    assert d["version"] == 0 and d["proyectos"] == {}


def test_api_guarda_y_lo_aplica(c: TestClient, store: Store) -> None:
    csrf = _login(c)
    h = {"x-csrf": csrf}
    r = c.put("/api/modelos", json={"if_version": 0, "cambios": {"resumen": "opus"}}, headers=h)
    assert r.status_code == 200 and r.json()["porDefecto"]["resumen"] == "opus"
    assert r.json()["version"] == 1
    assert modelos.modelo_de_tipo(store, "resumen") == "opus"
    assert c.get("/api/modelos").json()["porDefecto"]["resumen"] == "opus"
    # versión vieja: 409; modelo o tipo inventado: 400
    assert (
        c.put(
            "/api/modelos", json={"if_version": 0, "cambios": {"resumen": "haiku"}}, headers=h
        ).status_code
        == 409
    )
    for malo in ({"resumen": "gpt"}, {"zzz": "opus"}, {}, "texto"):
        r = c.put("/api/modelos", json={"if_version": 1, "cambios": malo}, headers=h)
        assert r.status_code == 400, malo
    assert (
        c.put("/api/modelos", json={"cambios": {"resumen": "haiku"}}, headers=h).status_code == 400
    )


def test_api_scopes_dice_el_modelo_de_la_conversacion(c: TestClient, store: Store) -> None:
    csrf = _login(c)
    assert c.get("/api/scopes").json()[0]["modelo"] == "opus"
    c.put(
        "/api/modelos",
        json={"if_version": 0, "cambios": {"conversacion": "fable"}},
        headers={"x-csrf": csrf},
    )
    assert c.get("/api/scopes").json()[0]["modelo"] == "fable"


def test_plugin_enlaza_el_venv_y_poda_enlaces_rotos(store: Store, tmp_path: Path) -> None:
    h = _plugin(tmp_path)
    (h / ".venv").mkdir()
    (h / "viejo").mkdir()
    destino = tmp_path / "plugin"
    p = modelos.plugin_de_ejecucion(h, store, destino)
    assert (p / ".venv").resolve() == (h / ".venv").resolve()  # sin segundo entorno de uv
    assert (p / "viejo").is_symlink()
    (h / "viejo").rmdir()
    modelos.plugin_de_ejecucion(h, store, destino)
    assert not (p / "viejo").is_symlink() and not (p / "viejo").exists()


# --- OpenCode como motor del run -------------------------------------------------------

OPENCODE_FALSO = """#!{python}
import json, sys
m = sys.argv[sys.argv.index("-m") + 1]
parte = {{"type": "text", "text": "listo con " + m}}
print(json.dumps({{"type": "text", "sessionID": "ses_1", "part": parte}}))
tokens = {{"input": 7, "output": 3, "cache": {{"read": 0, "write": 0}}}}
fin = {{"tokens": tokens, "cost": 0}}
print(json.dumps({{"type": "step_finish", "sessionID": "ses_1", "part": fin}}))
"""


@pytest.fixture
def opencode_falso(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import stat
    import sys

    f = tmp_path / "bin" / "opencode"
    f.parent.mkdir()
    f.write_text(OPENCODE_FALSO.format(python=sys.executable))
    f.chmod(f.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("BANDEJA_OPENCODE_BIN", str(f))
    return f


def test_un_tipo_con_cadena_corre_por_opencode_y_el_resto_por_claude(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, opencode_falso: Path
) -> None:
    for orden in (["init", "-q"], ["remote", "add", "origin", "https://example.com/r.git"]):
        subprocess.run(["git", "-C", str(cfg.scope("web").repo), *orden], check=True)
    modelos.guardar_cadenas(store, {"codigo": ["opencode/big-pickle", "opencode-go/kimi-k3"]}, 0)
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Código", None, "web-cto")
    modelos.marcar_sesion(store, sid, "codigo")
    run = asyncio.run(_correr(runner, sid, "arregla el bug"))
    assert run["status"] == "done", run
    assert run["motor"] == "opencode" and run["modelo"] == "opencode/big-pickle"
    assert run["result"] == "listo con opencode/big-pickle"
    assert run["tokens"] == {
        "opencode/big-pickle": {"input": 7, "output": 3, "cacheRead": 0, "cacheWrite": 0}
    }
    assert not argv_log.exists()  # `claude` ni se lanzó
    # Con las mismas reglas de trabajo que un run de Claude
    reglas = (runner.estado_opencode() / "reglas" / f"{sid}.md").read_text("utf-8")
    assert REGLA_RAMA in reglas and REGLA_ENTREGA in reglas
    sesion = store.get("sessions", sid)
    assert sesion is not None and sesion["data"]["motor"] == "opencode"
    assert sesion["data"]["started"] is True
    # Lo que escribe el usuario después va al mismo motor (la sesión no salta a Claude)
    run2 = asyncio.run(_correr(runner, sid, "ahora el test"))
    assert run2["motor"] == "opencode" and not argv_log.exists()
    assert runner._argv_opencode(sid, ["opencode/x"], "/d")[1] == "-P"  # sys.path sin el repo
    # Aunque el usuario elija un modelo a mano o desaparezca `opencode`, la sesión no salta a
    # `claude --resume` de una sesión que Claude nunca creó.
    store.update("sessions", sid, {"modelAuto": False}, store.get("sessions", sid)["version"])  # type: ignore[index]
    run3 = asyncio.run(_correr(runner, sid, "a mano"))
    assert run3["motor"] == "opencode" and not argv_log.exists()
    # Otro tipo, sin cadena, sigue con Claude
    otra = runner.new_session("web", "Resumen", None, "web-cos")
    modelos.marcar_sesion(store, otra, "resumen")
    asyncio.run(_correr(runner, otra, "resume"))
    assert _opcion(_argv(argv_log), "--model") == "haiku"


def test_un_modelo_de_opencode_elegido_a_mano_en_el_chat_corre_por_opencode(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, opencode_falso: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web-cos", model="opencode/big-pickle")
    run = asyncio.run(_correr(runner, sid, "hola"))
    assert run["status"] == "done", run
    assert run["motor"] == "opencode" and run["modelo"] == "opencode/big-pickle"
    assert run["result"] == "listo con opencode/big-pickle"
    assert not argv_log.exists()  # `claude` ni se lanzó
    ses = store.get("sessions", sid)
    assert ses is not None and ses["data"]["model"] == "opencode/big-pickle"
    assert asyncio.run(_correr(runner, sid, "otra"))["motor"] == "opencode"


def test_un_modelo_de_opencode_sin_opencode_o_en_una_sesion_de_claude_no_llega_a_claude(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    monkeypatch.setenv("BANDEJA_OPENCODE_BIN", str(tmp_path / "no-existe"))
    sid = runner.new_session("web", "Charla", None, "web-cos", model="opencode-go/kimi-k3")
    run = asyncio.run(_correr(runner, sid, "hola"))
    assert run.get("motor") is None and _opcion(_argv(argv_log), "--model") == "opus"
    ses = store.get("sessions", sid)  # lo que eligió el usuario no se pisa
    assert ses is not None and ses["data"]["model"] == "opencode-go/kimi-k3"
    assert ses["data"].get("motor") is None


def test_una_sesion_empezada_con_claude_no_salta_a_opencode_al_elegir_un_modelo_suyo(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, opencode_falso: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web-cos", model="sonnet")
    assert asyncio.run(_correr(runner, sid, "uno")).get("motor") is None
    doc = store.get("sessions", sid)
    assert doc is not None
    store.update(
        "sessions", sid, {"model": "opencode/big-pickle", "modelAuto": False}, doc["version"]
    )
    argv_log.unlink()
    run = asyncio.run(_correr(runner, sid, "dos"))
    assert run.get("motor") is None  # su historial es de Claude: OpenCode no lo leería
    argv = _argv(argv_log)
    assert "--resume" in argv and _opcion(argv, "--model") == "opus"


def test_sin_opencode_instalado_o_sin_modelos_libres_el_run_va_por_claude(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    argv_log: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    modelos.guardar_cadenas(store, {"codigo": ["opencode-go/kimi-k3"]}, 0)
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    monkeypatch.setenv("BANDEJA_OPENCODE_BIN", str(tmp_path / "no-existe"))
    sid = runner.new_session("web", "Código", None, "web-cto")
    modelos.marcar_sesion(store, sid, "codigo")
    run = asyncio.run(_correr(runner, sid, "uno"))
    assert run.get("motor") is None and _opcion(_argv(argv_log), "--model") == "sonnet"
    # Con el binario pero sin clave de Go (y sin gratis), tampoco
    falso = tmp_path / "opencode"
    falso.write_text("#!/bin/sh\n")
    falso.chmod(0o755)
    monkeypatch.setenv("BANDEJA_OPENCODE_BIN", str(falso))
    sid2 = runner.new_session("web", "Código 2", None, "web-cto")
    modelos.marcar_sesion(store, sid2, "codigo")
    run2 = asyncio.run(_correr(runner, sid2, "dos"))
    assert run2.get("motor") is None


def test_guardar_proyecto_con_el_store_vacio_no_fija_la_propuesta(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(modelos.PROPUESTA_CADENAS, "codigo_ligero", ["opencode/big-pickle"])
    modelos.guardar_proyecto(store, "p", {"codigo": "opus"}, if_version=0)
    assert modelos.leer(store)["cadenasGuardadas"] == {}
    assert modelos.cadena_de_tipo(store, "codigo_ligero") == ["opencode/big-pickle"]


def test_una_sesion_de_opencode_cuyo_tipo_ya_no_tiene_lista_empieza_de_cero_en_claude(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, opencode_falso: Path
) -> None:
    """Las sesiones que quedaron en OpenCode no pueden volver a él al vaciarse la lista."""
    modelos.guardar_cadenas(store, {"codigo": ["opencode/big-pickle"]}, 0)
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Código", None, "web-cto")
    modelos.marcar_sesion(store, sid, "codigo")
    run = asyncio.run(_correr(runner, sid, "uno"))
    assert run["motor"] == "opencode" and not argv_log.exists()
    # se apaga la lista del tipo: la siguiente respuesta va a Claude, sin `--resume`
    modelos.guardar_cadenas(store, {"codigo": []}, if_version=modelos.leer(store)["version"])
    run2 = asyncio.run(_correr(runner, sid, "dos"))
    assert run2.get("motor") is None
    argv = _argv(argv_log)
    assert "--resume" not in argv and _opcion(argv, "--session-id") == sid
    ses = store.get("sessions", sid)
    assert ses is not None and ses["data"].get("motor") is None and ses["data"]["started"] is True


# --- principal y secundaria ----------------------------------------------------------------------


def _uso(
    store: Store, u: float, resets: str = "2999-01-01T00:00:00Z", v: str = "five_hour"
) -> None:
    doc = store.get("uso", "claude")
    datos = {"windows": {v: {"utilization": u, "resetsAt": resets}}, "at": resets}
    store.set("uso", "claude", datos, doc["version"] if doc else None)


@pytest.mark.parametrize(
    "par",
    [
        ["opus", None],
        ["sonnet", "opencode/big-pickle"],
        ["opencode-go/kimi-k3", "haiku"],
        ["opencode-go/kimi-k3", "ollama/q"],
        ["ollama/q", None],
    ],
)
def test_lo_que_se_elige_es_lo_que_se_lee(store: Store, par: list[str | None]) -> None:
    """Si el par no vuelve igual, la pantalla enseña una cosa y el run usa otra."""
    modelos.guardar_orden(store, {"codigo": par}, 0)
    assert modelos.orden(modelos.leer(store))["codigo"] == par
    # Los otros escritores de `config/modelos` no se lo llevan por delante.
    modelos.guardar(store, {"resumen": "sonnet"}, 1)
    assert modelos.orden(modelos.leer(store))["codigo"] == par


@pytest.mark.parametrize(
    "par",
    [
        ["opus", "sonnet"],
        ["ollama/q", "sonnet"],
        ["opencode/a", "opencode/a"],
        ["x", None],
        ["opus"],
    ],
)
def test_un_par_que_no_sirve_de_respaldo_se_rechaza(store: Store, par: list[str | None]) -> None:
    with pytest.raises(ValueError):
        modelos.guardar_orden(store, {"codigo": par}, 0)


def test_con_claude_agotado_lo_nuevo_va_a_la_secundaria_y_lo_empezado_se_queda(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path, opencode_falso: Path
) -> None:
    modelos.guardar_orden(store, {"codigo": ["sonnet", "opencode/big-pickle"]}, 0)
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)

    def nueva() -> str:
        sid = runner.new_session("web", "Código", None, "web-cto")
        modelos.marcar_sesion(store, sid, "codigo")
        return sid

    _uso(store, 0.99)
    de_claude = nueva()
    assert asyncio.run(_correr(runner, de_claude, "uno")).get("motor") is None
    _uso(store, 1.0)
    de_otra = nueva()
    run = asyncio.run(_correr(runner, de_otra, "dos"))
    assert run["motor"] == "opencode" and run["modelo"] == "opencode/big-pickle"
    # Cada conversación sigue donde está su historial, también cuando Claude vuelve.
    assert asyncio.run(_correr(runner, de_claude, "tres")).get("motor") is None
    _uso(store, 1.0, resets="2020-01-01T00:00:00Z")
    assert asyncio.run(_correr(runner, de_otra, "cuatro"))["motor"] == "opencode"
    assert asyncio.run(_correr(runner, nueva(), "cinco")).get("motor") is None
    # Una skill no existe fuera de Claude: espera en vez de salir «hecha» sin hacer nada.
    _uso(store, 1.0)
    assert asyncio.run(_correr(runner, nueva(), "/mi-skill hoy")).get("motor") is None


def test_el_tope_semanal_de_opus_no_aparta_a_sonnet(store: Store) -> None:
    from bandeja import uso

    _uso(store, 1.0, v="seven_day_opus")
    assert uso.agotado(store, "opus") and not uso.agotado(store, "sonnet")


def test_api_quitar_los_modelos_por_proyecto(c: TestClient, store: Store) -> None:
    csrf = _login(c)
    modelos.guardar_orden(store, {"codigo": ["opus", "opencode/a"]}, 0)
    modelos.guardar_proyecto(store, "web", {"codigo": "haiku"}, 1)
    r = c.put(
        "/api/modelos", json={"if_version": 2, "quitarProyectos": True}, headers={"x-csrf": csrf}
    )
    assert r.json()["proyectos"] == {} and r.json()["orden"]["codigo"] == ["opus", "opencode/a"]
    assert modelos.modelo_de_tipo(store, "codigo", "web") == "opus"


def test_cambiar_la_principal_no_pierde_el_resto_de_una_lista_larga(store: Store) -> None:
    modelos.guardar_cadenas(store, {"codigo": ["opencode/a", "opencode/b", "opencode/c"]}, 0)
    modelos.guardar_orden(store, {"codigo": ["opencode/d", "opencode/b"]}, 1)
    assert modelos.cadena_de_tipo(store, "codigo") == ["opencode/d", "opencode/b", "opencode/c"]


def test_el_chat_nuevo_anuncia_la_secundaria_si_claude_esta_agotado(
    c: TestClient, store: Store, opencode_falso: Path
) -> None:
    """Si dice «Sonnet» y contesta otro, la persona no sabe a quién le escribe."""
    _login(c)
    modelos.guardar_orden(store, {"conversacion": ["sonnet", "opencode/big-pickle"]}, 0)
    assert c.get("/api/scopes").json()[0]["modelo"] == "sonnet"
    _uso(store, 1.0)
    assert c.get("/api/scopes").json()[0]["modelo"] == "opencode/big-pickle"


def test_una_conversacion_nueva_piensa_poco_con_opus(store: Store) -> None:
    assert modelos.modelo_de_tipo(store, "conversacion") == "opus"
    assert modelos.ESFUERZO_CONVERSACION == {"opus": "low"}
