"""Regla de brevedad de las conversaciones: interruptor, A/B por conversación y que llegue al run."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import brevedad
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config
from bandeja.runner import Runner
from bandeja.store import Store, VersionConflict

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")
PASS = "una-contraseña-larga"


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def test_de_serie_la_regla_a_esta_puesta(store: Store) -> None:
    assert brevedad.modo(store) == "a"
    assert brevedad.leer(store)["version"] == 0


def test_guardar_cambia_el_modo_y_deja_historial(store: Store) -> None:
    brevedad.guardar(store, "off", 0)
    assert brevedad.modo(store) == "off"
    datos = brevedad.leer(store)
    assert (
        datos["version"] == 1
        and datos["historial"][-1]["summary"] == "Corta (5 líneas) → Sin regla"
    )
    with pytest.raises(VersionConflict):
        brevedad.guardar(store, "a", 0)
    with pytest.raises(ValueError):
        brevedad.guardar(store, "inventado", 1)


def test_solo_las_conversaciones_de_la_persona() -> None:
    assert brevedad.es_conversacion({"scope": "web", "auto": False})
    for campo in ("auto", "task", "review", "launcher", "orquestador", "trabajo"):
        assert not brevedad.es_conversacion({campo: "x"}), campo


def test_el_azar_es_fijo_por_conversacion_y_reparte_al_50() -> None:
    ids = [f"sesion-{i}" for i in range(400)]
    brazos = [brevedad.azar(i) for i in ids]
    assert brazos == [brevedad.azar(i) for i in ids]
    assert 160 < brazos.count("a") < 240


def test_para_sesion_segun_el_modo(store: Store) -> None:
    conv: dict[str, Any] = {"scope": "web"}
    variante, texto = brevedad.para_sesion(store, "s1", conv)
    assert variante == "a" and "5 líneas" in texto
    brevedad.guardar(store, "b", 0)
    variante, texto = brevedad.para_sesion(store, "s1", conv)
    assert variante == "b" and "3 líneas" in texto
    brevedad.guardar(store, "off", 1)
    assert brevedad.para_sesion(store, "s1", conv) == (None, "")
    brevedad.guardar(store, "a", 2)
    assert brevedad.para_sesion(store, "s1", {"auto": True}) == (None, "")  # una ronda automática
    assert brevedad.para_sesion(store, "s1", {"task": "TAREA-1"}) == (None, "")


def test_en_el_experimento_el_brazo_se_mantiene(store: Store) -> None:
    brevedad.guardar(store, "ab", 0)
    sid = next(i for i in (f"x{n}" for n in range(50)) if brevedad.azar(i) == "control")
    assert brevedad.para_sesion(store, sid, {}) == ("control", "")  # sin regla, pero anotado
    sid_a = next(i for i in (f"x{n}" for n in range(50)) if brevedad.azar(i) == "a")
    assert brevedad.para_sesion(store, sid_a, {})[0] == "a"
    # Un brazo ya anotado manda sobre el azar (no se cambia a media conversación)
    assert brevedad.para_sesion(store, sid_a, {"brevedad": "control"}) == ("control", "")


# --- el runner ---------------------------------------------------------------------------------


@pytest.fixture
def cfg(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> Config:
    repo = tmp_path / "repo"
    repo.mkdir()
    return Config.model_validate(
        {
            "proyectos": {"web": {"repo": str(repo), "name": "Mi web"}},
            "run_timeout_s": 5,
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "opencode_claves": str(tmp_path / "cfg" / "opencode.json"),
            "runs_dir": str(tmp_path_factory.mktemp("estado") / "runs"),
        }
    )


@pytest.fixture
def argv_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    log = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(log))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-no")
    return log


def _system_prompt(log: Path) -> str:
    argv = list(json.loads(log.read_text().splitlines()[-1])["argv"])
    return str(argv[argv.index("--append-system-prompt") + 1])


async def _correr(runner: Runner, sid: str, prompt: str) -> None:
    rid = await runner.start(sid, prompt)
    await runner.wait(rid)


def test_la_regla_llega_al_run_y_se_anota_en_la_sesion(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web")
    asyncio.run(_correr(runner, sid, "hola"))
    assert brevedad.REGLAS["a"] in _system_prompt(argv_log)
    assert store.get("sessions", sid)["data"]["brevedad"] == "a"  # type: ignore[index]


def test_de_serie_pide_datos_en_tabla_o_grafico(store: Store) -> None:
    for variante in ("a", "b"):
        assert "tabla o un gráfico" in brevedad.REGLAS[variante]
    assert brevedad.para_sesion(store, "s1", {})[1] == brevedad.REGLAS[brevedad.DEFECTO]


def test_una_conversacion_sin_proyecto_tambien_lleva_la_regla(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("", "Suelta", None, "web")
    asyncio.run(_correr(runner, sid, "hola"))
    argv = list(json.loads(argv_log.read_text().splitlines()[-1])["argv"])
    assert brevedad.REGLAS["a"] in argv[argv.index("--system-prompt") + 1]


def test_con_el_interruptor_apagado_no_hay_regla(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    brevedad.guardar(store, "off", 0)
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Charla", None, "web")
    asyncio.run(_correr(runner, sid, "hola"))
    assert "Brevedad:" not in _system_prompt(argv_log)
    assert "brevedad" not in store.get("sessions", sid)["data"]  # type: ignore[index]


def test_una_tarea_automatica_no_lleva_la_regla(
    cfg: Config, store: Store, tmp_path: Path, argv_log: Path
) -> None:
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    sid = runner.new_session("web", "Tarea", "TAREA-1", "web-cto")
    sesion = store.get("sessions", sid)
    assert sesion is not None
    store.update("sessions", sid, {"auto": True}, sesion["version"])
    asyncio.run(_correr(runner, sid, "haz la tarea"))
    assert "Brevedad:" not in _system_prompt(argv_log)


# --- la API ------------------------------------------------------------------------------------


@pytest.fixture
def c(tmp_path: Path, store: Store) -> TestClient:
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


def _login(c: TestClient) -> str:
    return str(c.post("/login", json={"usuario": "ana", "password": PASS}).json()["csrf"])


def test_api_pide_sesion_y_csrf(c: TestClient) -> None:
    assert c.get("/api/brevedad").status_code == 401
    _login(c)
    assert c.put("/api/brevedad", json={"if_version": 0, "modo": "off"}).status_code == 403


def test_api_lee_y_cambia_el_modo(c: TestClient, store: Store) -> None:
    csrf = _login(c)
    d = c.get("/api/brevedad").json()
    assert d["modo"] == "a" and [m["id"] for m in d["modos"]] == ["off", "a", "b", "ab"]
    r = c.put("/api/brevedad", json={"if_version": 0, "modo": "ab"}, headers={"x-csrf": csrf})
    assert r.status_code == 200 and r.json()["modo"] == "ab"
    assert brevedad.modo(store) == "ab"
    malo = c.put("/api/brevedad", json={"if_version": 1, "modo": "nada"}, headers={"x-csrf": csrf})
    assert malo.status_code == 400
    viejo = c.put("/api/brevedad", json={"if_version": 0, "modo": "off"}, headers={"x-csrf": csrf})
    assert viejo.status_code == 409
