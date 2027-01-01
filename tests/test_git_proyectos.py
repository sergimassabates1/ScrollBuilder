"""Overrides de GitHub por proyecto en el store: valen en el siguiente run y la web
nunca escribe el fichero de configuración."""

from pathlib import Path

import pytest

from bandeja import git_proyectos
from bandeja.config import Config
from bandeja.permisos import reglas_nucleo
from bandeja.store import Store, VersionConflict


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def _cfg(tmp_path: Path) -> Config:
    scopes = {}
    for sid in ("web", "docs"):
        repo = tmp_path / sid
        repo.mkdir(exist_ok=True)
        scopes[sid] = {"repo": str(repo), "name": sid}
    scopes["web"]["git"] = {"remote": "upstream"}  # override del fichero
    return Config.model_validate({"proyectos": scopes, "adjuntos_dir": str(tmp_path / "adj")})


def test_sin_doc_vale_el_fichero(store: Store, tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    assert git_proyectos.leer(store) == {"proyectos": {}, "version": 0}
    assert git_proyectos.efectivo(cfg, store, "web").remote == "upstream"
    assert git_proyectos.efectivo(cfg, store, "web").merge is True
    assert git_proyectos.efectivo(cfg, store, "docs") == cfg.git_de("docs")
    assert git_proyectos.efectivo(cfg, store, None) == cfg.git
    assert git_proyectos.efectivo(cfg, store, "proyecto-nuevo") == cfg.git


def test_el_store_manda_sobre_el_fichero_y_solo_en_su_proyecto(
    store: Store, tmp_path: Path
) -> None:
    cfg = _cfg(tmp_path)
    doc = git_proyectos.guardar(store, "web", {"merge": False, "remote": "otro"}, if_version=0)
    assert doc["version"] == 1
    g = git_proyectos.efectivo(cfg, store, "web")
    assert (g.push, g.merge, g.remote) == (True, False, "otro")
    assert git_proyectos.efectivo(cfg, store, "docs").merge is True
    # null quita el campo y vuelve a lo del fichero
    git_proyectos.guardar(store, "web", {"remote": None, "merge": None}, if_version=1)
    assert git_proyectos.leer(store)["proyectos"] == {}
    assert git_proyectos.efectivo(cfg, store, "web").remote == "upstream"


def test_valida_y_versiona(store: Store) -> None:
    for malo in ({}, {"zzz": True}, {"push": "si"}, {"remote": "a b;rm"}, {"remote": 3}):
        with pytest.raises(ValueError):
            git_proyectos.guardar(store, "web", malo, if_version=0)
    with pytest.raises(ValueError):
        git_proyectos.guardar(store, "../x", {"push": False}, if_version=0)
    with pytest.raises(VersionConflict):
        git_proyectos.guardar(store, "web", {"push": False}, if_version=3)


def test_abrir_prs_ya_no_es_un_ajuste(store: Store) -> None:
    with pytest.raises(ValueError):
        git_proyectos.guardar(store, "web", {"pr": True}, if_version=0)
    # lo guardado antes de quitarlo no estorba
    store.set("config", "git", {"proyectos": {"web": {"pr": True, "push": False}}}, None)
    assert git_proyectos.override(store, "web") == {"push": False}


def test_las_reglas_del_run_siguen_al_store_y_el_fichero_no_cambia(
    store: Store, tmp_path: Path
) -> None:
    ruta = tmp_path / "nucleo.json"
    ruta.write_text(_cfg(tmp_path).model_dump_json())
    antes = ruta.read_bytes()
    cfg = _cfg(tmp_path)
    datos = tmp_path / "datos"

    def reglas(scope: str) -> dict[str, list[str]]:
        return reglas_nucleo(cfg, datos, cfg.scope(scope).repo, scope, store=store)

    base_a, base_b = reglas("web"), reglas("docs")
    git_proyectos.guardar(store, "web", {"push": False}, if_version=0)
    con_push = reglas("web")
    assert con_push != base_a and reglas("docs") == base_b
    assert any(r.startswith("Bash(git push") for r in base_a["allow"])
    assert not any(r.startswith("Bash(git push") for r in con_push["allow"])
    assert any(r.startswith("Bash(git push") for r in con_push["deny"])
    assert ruta.read_bytes() == antes  # el fichero versionado no se toca


def test_el_run_lanza_con_los_permisos_de_git_del_store(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    import json

    from bandeja.runner import Runner

    fake = str(Path(__file__).parent / "fixtures" / "fake_claude.py")
    log = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(log))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-no")
    cfg = Config.model_validate(
        {
            "proyectos": {s: {"repo": str(tmp_path / s), "name": s} for s in ("web", "docs")},
            "run_timeout_s": 5,
            "adjuntos_dir": str(tmp_path / "adj"),
            "runs_dir": str(tmp_path / "estado" / "runs"),
        }
    )
    for s in ("web", "docs"):
        (tmp_path / s).mkdir(exist_ok=True)
    git_proyectos.guardar(store, "web", {"push": False}, if_version=0)
    (tmp_path / "datos").mkdir()
    runner = Runner(store, cfg, tmp_path / "datos", claude_bin=fake)

    async def correr(sid: str) -> None:
        await runner.wait(await runner.start(sid, "hola"))

    for scope in ("web", "docs"):
        asyncio.run(correr(runner.new_session(scope, "Charla", None, f"{scope}-jefe")))
    permisos = []
    for linea in log.read_text().splitlines():
        argv = json.loads(linea)["argv"]
        permisos.append(json.loads(argv[argv.index("--settings") + 1])["permissions"])
    con_push = [any(r.startswith("Bash(git push") for r in p["allow"]) for p in permisos]
    assert con_push == [False, True]


def test_un_pr_apagado_ya_guardado_sigue_sin_dejar_fusionar(store: Store) -> None:
    store.set("config", "git", {"proyectos": {"demo": {"pr": False}}}, None)
    assert git_proyectos.override(store, "demo") == {"merge": False}
    # al guardar otra cosa, lo que queda escrito es `merge`, que se puede volver a encender
    doc = git_proyectos.guardar(store, "demo", {"push": True}, if_version=1)
    assert doc["data"]["proyectos"]["demo"] == {"push": True, "merge": False}
    doc = git_proyectos.guardar(store, "demo", {"merge": True}, if_version=2)
    assert doc["data"]["proyectos"]["demo"] == {"push": True, "merge": True}
