"""Sobrescritura de modelos por proyecto: se guarda, manda en ese proyecto y se aplica."""

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bandeja import modelos
from bandeja.config import Config
from bandeja.runner import Runner
from bandeja.store import Store, VersionConflict

FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")


@pytest.fixture(autouse=True)
def _tipos_de_extension() -> Iterator[None]:
    """Los tipos de agente son globales (los registra una extensión): aquí `cto` (código) y `revisor` (supervisión)."""
    skills, agentes = dict(modelos.SKILL_TIPO), dict(modelos.AGENTE_TIPO)
    modelos.registrar_tipos_agente({"cto": "codigo", "revisor": "supervision"})
    yield
    modelos.SKILL_TIPO.clear()
    modelos.SKILL_TIPO.update(skills)
    modelos.AGENTE_TIPO.clear()
    modelos.AGENTE_TIPO.update(agentes)


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def test_guardar_proyecto_pone_y_quita_la_sobrescritura(store: Store) -> None:
    doc = modelos.guardar_proyecto(store, "web", {"codigo": "opus"}, if_version=0)
    assert doc["version"] == 1
    assert modelos.leer(store)["proyectos"] == {"web": {"codigo": "opus"}}
    assert modelos.modelo_de_tipo(store, "codigo", "web") == "opus"
    assert modelos.modelo_de_tipo(store, "codigo", "docs") == "sonnet"
    assert modelos.modelo_de_tipo(store, "codigo") == "sonnet"
    # None = «igual que el global»: se quita; sin nada, el proyecto desaparece
    modelos.guardar_proyecto(store, "web", {"codigo": None}, if_version=1)
    assert modelos.leer(store)["proyectos"] == {}
    assert modelos.modelo_de_tipo(store, "codigo", "web") == "sonnet"


def test_guardar_proyecto_conserva_el_global_y_el_global_conserva_proyectos(store: Store) -> None:
    modelos.guardar(store, {"resumen": "sonnet"}, if_version=0)
    modelos.guardar_proyecto(store, "web", {"supervision": "haiku"}, if_version=1)
    cfg = modelos.leer(store)
    assert cfg["porDefecto"]["resumen"] == "sonnet"
    assert cfg["proyectos"] == {"web": {"supervision": "haiku"}}
    # si el global cambia, la sobrescritura del proyecto sigue mandando
    modelos.guardar(store, {"supervision": "fable"}, if_version=2)
    assert modelos.modelo_de_tipo(store, "supervision", "web") == "haiku"
    assert modelos.modelo_de_tipo(store, "supervision", "docs") == "fable"


def test_guardar_proyecto_rechaza_lo_que_no_vale(store: Store) -> None:
    for malo in ({}, {"zzz": "opus"}, {"codigo": "gpt"}, {"codigo": 3}):
        with pytest.raises(ValueError):
            modelos.guardar_proyecto(store, "web", malo, if_version=0)
    for scope in ("", "../x", "a b"):
        with pytest.raises(ValueError):
            modelos.guardar_proyecto(store, scope, {"codigo": "opus"}, if_version=0)
    with pytest.raises(VersionConflict):
        modelos.guardar_proyecto(store, "web", {"codigo": "opus"}, if_version=7)
    assert modelos.leer(store)["proyectos"] == {}


def test_la_regla_y_los_agentes_siguen_al_proyecto(store: Store, tmp_path: Path) -> None:
    h = tmp_path / "harness"
    (h / "agents").mkdir(parents=True)
    (h / "agents" / "cto.md").write_text("---\nname: cto\nmodel: opus\n---\ncuerpo\n")
    modelos.guardar_proyecto(store, "web", {"codigo": "haiku"}, if_version=0)
    assert "(codigo): `sonnet`" in modelos.regla_modelos(store)
    assert "(codigo): `haiku`" in modelos.regla_modelos(store, "web")
    assert modelos.modelo_de_agente(store, "cto", "web") == "haiku"
    assert modelos.modelo_de_agente(store, "cto") == "sonnet"
    p = modelos.plugin_de_ejecucion(h, store, tmp_path / "pl", "web")
    assert "model: haiku" in (p / "agents" / "cto.md").read_text()
    p = modelos.plugin_de_ejecucion(h, store, tmp_path / "pl2", "otro")
    assert "model: sonnet" in (p / "agents" / "cto.md").read_text()


def test_carpeta_del_plugin_por_proyecto(store: Store, tmp_path: Path) -> None:
    base = tmp_path / "plugin"
    assert modelos.carpeta_plugin(store, base, "web") == base
    modelos.guardar_proyecto(store, "web", {"codigo": "haiku"}, if_version=0)
    assert modelos.carpeta_plugin(store, base, "web") == tmp_path / "plugin-web"
    assert modelos.carpeta_plugin(store, base, "docs") == base
    assert modelos.carpeta_plugin(store, base, None) == base


# --- el oráculo: un modelo sobrescrito se usa en un run de ese proyecto -------------------------


@pytest.fixture
def cfg(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> Config:
    h = tmp_path / "harness"
    (h / "agents").mkdir(parents=True)
    (h / "agents" / "cto.md").write_text("---\nname: cto\nmodel: opus\n---\ncuerpo\n")
    (h / ".claude-plugin").mkdir()
    (h / ".claude-plugin" / "plugin.json").write_text("{}")
    scopes: dict[str, Any] = {}
    for sid in ("web", "docs"):
        repo = tmp_path / sid
        repo.mkdir()
        scopes[sid] = {"repo": str(repo), "name": sid}
    return Config.model_validate(
        {
            "plugin_dir": str(h),
            "proyectos": scopes,
            "run_timeout_s": 5,
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "runs_dir": str(tmp_path_factory.mktemp("estado") / "runs"),
        }
    )


def _argv(log: Path, i: int = -1) -> list[str]:
    return list(json.loads(log.read_text().splitlines()[i])["argv"])


def _opcion(argv: list[str], nombre: str) -> str:
    return argv[argv.index(nombre) + 1]


async def _correr(runner: Runner, sid: str, prompt: str) -> dict[str, Any]:
    rid = await runner.start(sid, prompt)
    return dict((await runner.wait(rid))["data"])


def test_un_run_del_proyecto_usa_su_modelo_y_el_otro_el_global(
    cfg: Config,
    store: Store,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(log))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-no")
    modelos.guardar_proyecto(store, "web", {"conversacion": "haiku", "codigo": "fable"}, 0)
    runner = Runner(store, cfg, tmp_path, claude_bin=FAKE)
    mio = runner.new_session("web", "Charla", None, "web-cos")
    otro = runner.new_session("docs", "Charla", None, "docs-cos")
    run_mio = asyncio.run(_correr(runner, mio, "hola"))
    run_otro = asyncio.run(_correr(runner, otro, "hola"))
    assert (run_mio["tipo"], run_mio["modelo"]) == ("conversacion", "haiku")
    assert (run_otro["tipo"], run_otro["modelo"]) == ("conversacion", "sonnet")
    a_mio, a_otro = _argv(log, 0), _argv(log, 1)
    assert _opcion(a_mio, "--model") == "haiku" and _opcion(a_otro, "--model") == "sonnet"
    # los subagentes y la regla de la sesión principal también salen con el del proyecto
    assert "(codigo): `fable`" in _opcion(a_mio, "--append-system-prompt")
    assert "(codigo): `sonnet`" in _opcion(a_otro, "--append-system-prompt")
    pl_mio, pl_otro = Path(_opcion(a_mio, "--plugin-dir")), Path(_opcion(a_otro, "--plugin-dir"))
    assert pl_mio != pl_otro
    assert "model: fable" in (pl_mio / "agents" / "cto.md").read_text()
    assert "model: sonnet" in (pl_otro / "agents" / "cto.md").read_text()
    # quitar la sobrescritura vuelve al global en el siguiente run de la misma sesión
    modelos.guardar_proyecto(store, "web", {"conversacion": None, "codigo": None}, 1)
    asyncio.run(_correr(runner, mio, "otra"))
    assert _opcion(_argv(log), "--model") == "sonnet"


def test_un_proyecto_que_solo_cambia_la_conversacion_no_genera_plugin_propio(
    store: Store, tmp_path: Path
) -> None:
    base = tmp_path / "plugin"
    modelos.guardar_proyecto(store, "web", {"conversacion": "haiku"}, if_version=0)
    assert modelos.carpeta_plugin(store, base, "web") == base
    modelos.guardar_proyecto(store, "web", {"supervision": "haiku"}, if_version=1)
    assert modelos.carpeta_plugin(store, base, "web") == tmp_path / "plugin-web"


def test_se_podan_los_plugins_de_proyectos_que_ya_no_los_necesitan(
    store: Store, tmp_path: Path
) -> None:
    base = tmp_path / "plugin"
    for sid in ("web", "docs", "viejo"):
        (tmp_path / f"plugin-{sid}").mkdir()
    modelos.guardar_proyecto(store, "web", {"codigo": "haiku"}, if_version=0)
    ahora = (tmp_path / "plugin-viejo").stat().st_mtime
    # recién tocados: no se podan
    assert modelos.podar_plugins(store, base, ahora=ahora + 60) == []
    # sin uso desde hace más de un día: caen los que ya no tienen sobrescritura de agentes
    quitados = modelos.podar_plugins(store, base, ahora=ahora + 2 * 24 * 3600)
    assert sorted(quitados) == ["plugin-docs", "plugin-viejo"]
    assert (tmp_path / "plugin-web").is_dir() and not (tmp_path / "plugin-viejo").exists()
