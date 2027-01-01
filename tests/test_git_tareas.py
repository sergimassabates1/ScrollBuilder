"""La rama, el PR y la fase de cada tarea en una instalación cualquiera, y la regla de cierre."""

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja import cli, git_tareas, integradas
from bandeja.cli_tablero import db_path
from bandeja.config import cargar_config, guardar_efectiva
from bandeja.store import Store

AHORA = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
CIERRE = json.dumps({"status": "done"})


def _git(repo: Path, *args: str) -> str:
    orden = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args]
    return subprocess.run(orden, check=True, capture_output=True, text=True).stdout.strip()


class GitHub:
    """Un `gh` falso: los PRs que haya en `prs`, o el fallo de una máquina sin sesión."""

    def __init__(self) -> None:
        self.prs: list[dict[str, Any]] = []
        self.caido = False
        self.sin_checks = False  # un token que no puede leer el CI

    def __call__(self, argv: list[str], entrada: str = "") -> tuple[int, str]:
        if self.caido:
            return 4, "no has iniciado sesión"
        if self.sin_checks and "statusCheckRollup" in argv[-1]:
            return 1, "Resource not accessible by personal access token"
        estado = argv[argv.index("--state") + 1]
        return 0, json.dumps([p for p in self.prs if estado == "all" or p["state"] == "OPEN"])

    def pr(self, sha: str, state: str = "OPEN") -> None:
        fusion = {"oid": sha} if state == "MERGED" else None
        self.prs = [
            {
                "number": 7,
                "title": "t-1: el cambio",
                "state": state,
                "headRefName": "feat/t-1-cambio",
                "headRefOid": sha,
                "mergeCommit": fusion,
                "url": "https://github.com/ana/demo/pull/7",
                "updatedAt": "2026-12-01T11:00:00Z",
                "statusCheckRollup": [{"status": "COMPLETED", "conclusion": "SUCCESS"}],
            }
        ]


@pytest.fixture
def gh(monkeypatch: pytest.MonkeyPatch) -> GitHub:
    falso = GitHub()
    monkeypatch.setattr(git_tareas, "ejecutar", falso)
    monkeypatch.setattr(git_tareas.shutil, "which", lambda exe: f"/usr/bin/{exe}")
    return falso


@pytest.fixture
def instalacion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str, Store]:
    """Un proyecto con su remoto en GitHub, una rama de la tarea T-1 y la config que lo apunta."""
    repo = tmp_path / "demo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "inicio")
    _git(repo, "remote", "add", "origin", "git@github.com:ana/demo.git")
    _git(repo, "switch", "-q", "-c", "feat/t-1-cambio")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "el cambio (T-1)")
    sha = _git(repo, "rev-parse", "HEAD")
    conf = tmp_path / "bandeja.toml"
    conf.write_text(f'data_dir = "{tmp_path}"\n[proyectos.demo]\nrepo = "{repo}"\nname = "Demo"\n')
    monkeypatch.setenv("BANDEJA_CONFIG", str(conf))
    monkeypatch.setenv("BANDEJA_DB", str(tmp_path / "t.db"))
    store = Store(tmp_path / "t.db")
    store.set("tasks", "T-1", {"scope": "demo", "status": "running"}, None)
    return conf, sha, store


def _cerrar(capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    version = Store(db_path()).get("tasks", "T-1")["version"]  # type: ignore[index]
    codigo = cli.main(
        [
            "tablero",
            "update",
            "--coll",
            "tasks",
            "--id",
            "T-1",
            "--data",
            CIERRE,
            "--if-version",
            str(version),
        ]
    )
    return codigo, capsys.readouterr().err


def test_la_tarea_recibe_su_rama_pr_y_fase(
    instalacion: tuple[Path, str, Store], gh: GitHub
) -> None:
    conf, sha, store = instalacion
    gh.pr(sha)
    gh.sin_checks = True
    assert git_tareas.actualizar(cargar_config(conf), store, AHORA) == ["T-1"]
    git = store.get("tasks", "T-1")["data"]["git"]  # type: ignore[index]
    assert git["prs"][0]["n"] == 7 and git["branches"][0]["name"] == "feat/t-1-cambio"
    assert git["fase"] == "sin-subir"  # la rama aún no está en `origin`: manda lo más urgente
    # Sin cambios no se reescribe, y un `gh` sin sesión no borra lo que se sabía.
    assert git_tareas.actualizar(cargar_config(conf), store, AHORA) == []
    gh.caido = True
    assert git_tareas.actualizar(cargar_config(conf), store, AHORA) == []
    assert store.get("tasks", "T-1")["data"]["git"] == git  # type: ignore[index]


def test_con_el_pr_abierto_no_se_cierra_y_fusionado_si(
    instalacion: tuple[Path, str, Store], gh: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    _, sha, store = instalacion
    gh.pr(sha)  # aún sin `git` guardado: se pregunta en el momento de cerrar
    codigo, error = _cerrar(capsys)
    assert codigo == 2 and "#7 sigue sin fusionar" in error
    gh.pr(sha, "MERGED")
    assert _cerrar(capsys)[0] == 0
    assert store.get("tasks", "T-1")["data"]["status"] == "done"  # type: ignore[index]


def test_con_copia_desplegada_no_se_cierra_hasta_que_lo_tiene(
    instalacion: tuple[Path, str, Store], gh: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    conf, sha, _ = instalacion
    repo = conf.parent / "demo"
    copia = conf.parent / "produccion"
    _git(conf.parent, "clone", "-q", "--branch", "main", str(repo), str(copia))
    conf.write_text(conf.read_text() + f'despliegue = "{copia}"\n')
    gh.pr(sha, "MERGED")
    codigo, error = _cerrar(capsys)
    assert codigo == 2 and "no desplegado" in error
    _git(copia, "merge", "-q", "origin/feat/t-1-cambio")
    assert _cerrar(capsys)[0] == 0


def test_una_sesion_ve_lo_mismo_que_el_servidor_sin_copia_desplegada(
    instalacion: tuple[Path, str, Store],
    gh: GitHub,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Las sesiones leen la config efectiva (JSON): sin `despliegue`, lo fusionado salía «sin
    desplegar» y no se podía cerrar."""
    conf, sha, store = instalacion
    efectiva = guardar_efectiva(cargar_config(conf), conf.parent / "config-efectiva.json")
    monkeypatch.setenv("BANDEJA_CONFIG", str(efectiva))
    gh.pr(sha, "MERGED")
    git_tareas.actualizar(cargar_config(), store, AHORA)
    assert store.get("tasks", "T-1")["data"]["git"]["fase"] == "integrado"  # type: ignore[index]
    assert _cerrar(capsys)[0] == 0


def test_sin_gh_vale_lo_guardado(
    instalacion: tuple[Path, str, Store], gh: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    conf, sha, store = instalacion
    gh.pr(sha)
    git_tareas.actualizar(cargar_config(conf), store, AHORA)
    gh.caido = True
    assert _cerrar(capsys)[0] == 2
    # Y sin nada guardado no se bloquea: quien no usa GitHub cierra como siempre.
    version = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    store.update("tasks", "T-1", {"git": {"__delete__": True}}, version)
    assert _cerrar(capsys)[0] == 0


def _subida_hace_tiempo(repo: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """La rama de T-1, con un commit viejo y ya en `origin`."""
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-01-01T00:00:00Z")
    _git(repo, "commit", "-q", "--amend", "--allow-empty", "--no-edit")
    sha = _git(repo, "rev-parse", "HEAD")
    _git(repo, "update-ref", "refs/remotes/origin/feat/t-1-cambio", sha)
    return sha


@pytest.mark.parametrize("pasa", ["se borra la rama", "el proyecto se queda sin GitHub"])
def test_el_aviso_no_sobrevive_a_lo_que_avisaba(
    instalacion: tuple[Path, str, Store], gh: GitHub, monkeypatch: pytest.MonkeyPatch, pasa: str
) -> None:
    conf, _, store = instalacion
    repo = conf.parent / "demo"
    _subida_hace_tiempo(repo, monkeypatch)
    git_tareas.actualizar(cargar_config(conf), store, AHORA)
    assert store.get("tasks", "T-1")["data"]["git"]["atascada"] is True  # type: ignore[index]
    if pasa == "se borra la rama":
        _git(repo, "switch", "-q", "main")
        _git(repo, "branch", "-q", "-D", "feat/t-1-cambio")
        _git(repo, "update-ref", "-d", "refs/remotes/origin/feat/t-1-cambio")
        # Con `gh` caído no se sabe nada nuevo: se conserva
        gh.caido = True
        assert git_tareas.actualizar(cargar_config(conf), store, AHORA) == []
        gh.caido = False
    else:
        _git(repo, "remote", "remove", "origin")
    assert git_tareas.actualizar(cargar_config(conf), store, AHORA) == ["T-1"]
    git = store.get("tasks", "T-1")["data"].get("git")  # type: ignore[index]
    assert not (git or {}).get("atascada")
    assert git_tareas.actualizar(cargar_config(conf), store, AHORA) == []


@pytest.mark.parametrize(
    "git", [{"prs": ["#7"]}, {"branches": ["feat/x"], "prs": 7}, "feat/x", ["#7"], {"directos": 3}]
)
def test_una_tarea_con_git_escrito_a_mano_no_para_las_demas(
    instalacion: tuple[Path, str, Store], gh: GitHub, git: Any
) -> None:
    conf, sha, store = instalacion
    gh.pr(sha)
    at = "2026-12-01T10:00:00Z"
    aceptada = {
        "lane": {"entregada": at},
        "deliverable": {"at": at},
        "veredicto": {"accion": "aceptar", "entrega": at},
    }
    tarea = {"scope": "demo", "status": "running", "git": git}
    store.set("tasks", "T-2", tarea, None)
    store.set("tasks", "T-3", {**tarea, **aceptada}, None)
    assert "T-1" in git_tareas.actualizar(cargar_config(conf), store, AHORA)
    assert git_tareas.sin_desplegar(git) is None
    # Aceptada, pero sin nada publicado de verdad: no se da por hecha
    assert store.get("tasks", "T-3")["data"]["status"] == "running"  # type: ignore[index]


def test_un_ci_cancelado_no_es_verde(
    instalacion: tuple[Path, str, Store], gh: GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    conf, _, store = instalacion
    gh.pr(_subida_hace_tiempo(conf.parent / "demo", monkeypatch))
    gh.prs[0]["statusCheckRollup"] = [{"status": "COMPLETED", "conclusion": "CANCELLED"}]
    git_tareas.actualizar(cargar_config(conf), store, AHORA)
    assert store.get("tasks", "T-1")["data"]["git"]["fase"] == "pr-abierto"  # type: ignore[index]


def test_un_pr_subido_con_main_dentro_solo_cuenta_para_sus_tareas(tmp_path: Path) -> None:
    """Si falla, unir main en la rama y subirla así cuelga el PR a todas las tareas que main llevaba
    de más, y vuelven a revisión sin nada nuevo suyo."""
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "inicio")
    _git(repo, "switch", "-q", "-c", "feat/t-1")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "T-1: lo suyo")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "T-3: viaja en el mismo PR")
    cabeza = _git(repo, "rev-parse", "HEAD")
    _git(repo, "switch", "-q", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "T-2: de otra")
    _git(repo, "switch", "-q", "feat/t-1")
    _git(repo, "merge", "-q", "--no-ff", "main", "-m", "Une main en la rama")
    fusion = _git(repo, "rev-parse", "HEAD")
    _git(repo, "branch", "-f", "main", fusion)
    pr = {
        "number": 1,
        "title": "T-1: lo suyo",
        "state": "MERGED",
        "headRefName": "feat/t-1",
        "headRefOid": cabeza,
        "mergeCommit": {"oid": fusion},
        "url": "u",
    }
    datos = git_tareas.collect(
        [("ana/demo", repo)], lambda _: [pr], git_tareas.ids_de(["T-1", "T-2", "T-3"])
    )
    assert {t for t, d in datos.items() if d["prs"]} == {"T-1", "T-3"}
    assert {t for t, d in datos.items() if d.get("directos")} == {"T-2"}


@pytest.fixture
def directa(instalacion: tuple[Path, str, Store], gh: GitHub) -> tuple[Path, Store]:
    """El cambio de T-1, subido a main sin PR."""
    conf, sha, store = instalacion
    _git(conf.parent / "demo", "branch", "-f", "main", sha)
    return conf, store


def test_lo_subido_directo_a_main_se_entrega_una_vez(
    directa: tuple[Path, Store], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si falla, una tarea que se publicó sin PR se queda en marcha para siempre, o se entrega en
    bucle."""
    conf, store = directa
    cfg = cargar_config(conf)
    monkeypatch.setattr(integradas, "instalado", lambda: None)
    store.update("tasks", "T-1", {"owner": "demo-cto"}, 1)
    git_tareas.actualizar(cfg, store, AHORA)
    assert integradas.pasada(cfg, store, AHORA) == ["T-1"]
    doc = store.get("tasks", "T-1")
    assert doc is not None and doc["data"]["lane"]["entregada"]
    store.update("tasks", "T-1", {"lane": {"by": "demo-cto"}}, doc["version"])
    git_tareas.actualizar(cfg, store, AHORA)
    assert integradas.pasada(cfg, store, AHORA) == []


def test_lo_aceptado_que_se_subio_directo_se_cierra(directa: tuple[Path, Store]) -> None:
    """Si falla, la persona acepta en el Feed algo publicado sin PR y le vuelve a salir."""
    conf, store = directa
    at = "2026-12-01T10:00:00Z"
    aceptada = {
        "lane": {"entregada": at},
        "deliverable": {"at": at},
        "veredicto": {"accion": "aceptar", "entrega": at},
    }
    store.update("tasks", "T-1", aceptada, 1)
    git_tareas.actualizar(cargar_config(conf), store, AHORA)
    assert store.get("tasks", "T-1")["data"]["status"] == "done"  # type: ignore[index]
