"""Lo ya fusionado e instalado se entrega solo, una vez, y no vuelve a la cola sin revisión."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import actualizacion, ciclo, cola, git_tareas, integradas, revision
from bandeja.config import Config, cargar_config
from bandeja.store import Store
from bandeja.tareas import por_revisar

AHORA = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
ANTES = "2026-12-01T09:00:00Z"
PR_JSON = {
    "comments": [{"body": "APROBADO (revisión independiente, commit abc)\nbien"}],
    "statusCheckRollup": [{"status": "COMPLETED", "conclusion": "SUCCESS"}],
}


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    repo = tmp_path / "demo"
    repo.mkdir()
    conf = tmp_path / "bandeja.toml"
    conf.write_text(f'data_dir = "{tmp_path}"\n[proyectos.demo]\nrepo = "{repo}"\nname = "Demo"\n')
    return cargar_config(conf)


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Store:
    monkeypatch.setattr(integradas, "ejecutar", lambda argv: (0, json.dumps(PR_JSON)))
    monkeypatch.setattr(integradas, "instalado", lambda: None)
    return Store(tmp_path / "t.db")


def _git_de(*prs: tuple[int, str, str], fase: str = "integrado") -> dict[str, Any]:
    return {
        "fase": fase,
        "prs": [
            {"repo": "ana/demo", "n": n, "state": state, "mergeSha": sha, "url": "u", "at": ANTES}
            for n, state, sha in prs
        ],
    }


def _tarea(store: Store, tid: str = "T-1", **mas: Any) -> None:
    datos = {
        "scope": "demo",
        "status": "running",
        "owner": "demo-cto",
        "oracle": "se ve",
        "lane": {"by": "demo-cto", "beatAt": ANTES, "session": "s1"},
        "git": _git_de((7, "merged", "a" * 40)),
    }
    store.set("tasks", tid, datos | mas, None)


def _run(store: Store, status: str, fin: str | None = ANTES) -> None:
    store.set("sessions", "s1", {"scope": "demo", "task": "T-1", "launcher": True}, None)
    datos = {"session": "s1", "status": status, "createdAt": ANTES, "endedAt": fin}
    store.set("runs", "r1", datos, None)


def _data(store: Store, tid: str = "T-1") -> dict[str, Any]:
    doc = store.get("tasks", tid)
    assert doc is not None
    return dict(doc["data"])


def test_entrega_una_vez_lo_instalado_de_una_conversacion_acabada(
    cfg: Config, store: Store
) -> None:
    _tarea(store, deliverable={"at": ANTES, "done": ["el botón"], "visuales": ["v1"]})
    _run(store, "done")
    assert integradas.pasada(cfg, store, AHORA) == ["T-1"]
    t = _data(store)
    assert t["status"] == "running" and t["lane"]["entregada"]
    assert t["deliverable"]["visuales"] == ["v1"] and t["deliverable"]["done"][0] == "el botón"
    assert any("APROBADO" in x for x in t["deliverable"]["check"]["evidence"])
    assert t["deliverableLog"][0]["at"] == ANTES
    assert [e.task for e in revision.pendientes(store).entregas] == ["T-1"]
    assert integradas.pasada(cfg, store, AHORA) == []


def test_fusionado_sin_instalar_no_se_entrega(
    cfg: Config, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(integradas, "instalado", lambda: ("Ana/Demo", "b" * 40))
    dentro = False
    monkeypatch.setattr(integradas, "_contiene", lambda *a: dentro)
    _tarea(store)
    assert integradas.pasada(cfg, store, AHORA) == []
    dentro = True
    assert integradas.pasada(cfg, store, AHORA) == ["T-1"]


def test_la_copia_desplegada_que_aun_no_lo_tiene(cfg: Config, store: Store) -> None:
    _tarea(store, git=_git_de((7, "merged", "a" * 40), fase="fusionado"))
    assert integradas.pasada(cfg, store, AHORA) == []


@pytest.mark.parametrize(
    "cambio",
    [
        {"git": _git_de((7, "merged", "a" * 40), (8, "open", "b" * 40), fase="pr-abierto")},
        {"owner": "yo"},
        {"lane": {"by": "demo-cto", "beatAt": "2026-12-01T11:50:00Z"}},
        {"question": {"to": "yo", "text": "¿?"}},
    ],
)
def test_no_se_toca(cfg: Config, store: Store, cambio: dict[str, Any]) -> None:
    _tarea(store, **cambio)
    assert integradas.pasada(cfg, store, AHORA) == []


def test_no_se_toca_con_alguien_trabajando(cfg: Config, store: Store) -> None:
    _tarea(store)
    _run(store, "running", None)
    assert integradas.pasada(cfg, store, AHORA) == []


def test_devuelta_por_la_revision_no_se_reentrega_con_el_mismo_commit(
    cfg: Config, store: Store
) -> None:
    _tarea(store)
    assert integradas.pasada(cfg, store, AHORA) == ["T-1"]
    version = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    relanzada = {"status": "running", "lane": {"by": "demo-cto", "beatAt": ANTES}}
    store.update("tasks", "T-1", relanzada, version)
    assert integradas.pasada(cfg, store, AHORA + timedelta(hours=2)) == []
    # con otra fusión, sí
    version = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    git = _git_de((7, "merged", "a" * 40), (9, "merged", "c" * 40))
    store.update("tasks", "T-1", {"git": git}, version)
    assert integradas.pasada(cfg, store, AHORA + timedelta(hours=2)) == ["T-1"]


def test_la_entregada_a_mano_queda_apuntada(cfg: Config, store: Store) -> None:
    _tarea(store, lane={"by": "demo-revisor", "entregada": ANTES})
    assert integradas.pasada(cfg, store, AHORA) == []
    assert _data(store)["integrada"]["commits"] == ["a" * 40]


def test_lo_integrado_no_vuelve_a_la_cola_sin_revision(cfg: Config, store: Store) -> None:
    _tarea(store, lane={"by": "demo-cto", "session": "s1", "bandejaSession": "s1"})
    _run(store, "done")
    assert ciclo.devolver_sin_entrega(store, AHORA) == []
    assert _data(store)["status"] == "running"


def test_en_la_cola_solo_lo_fusionado_despues_de_volver(cfg: Config, store: Store) -> None:
    historial = [
        {"at": "2026-12-01T07:00:00Z", "status": "running"},
        {"at": "2026-12-01T08:00:00Z", "status": "frontier"},
    ]
    _tarea(store, "T-1", status="frontier", lane=None, timeline=historial)
    despues = [historial[0], {"at": "2026-12-01T10:00:00Z", "status": "frontier"}]
    visto = {"vistos": {"a" * 40: "2026-12-01T09:30:00Z"}}
    _tarea(store, "T-2", status="frontier", lane=None, timeline=despues, integrada=visto)
    assert integradas.pasada(cfg, store, AHORA) == ["T-1"]
    assert _data(store)["status"] == "running"


def test_dos_tareas_en_un_mismo_pr(tmp_path: Path) -> None:
    repo = tmp_path / "r"
    repo.mkdir()
    g = ["-c", "user.name=t", "-c", "user.email=t@example.com"]

    def git(*args: str) -> str:
        return git_tareas._git(repo, *g, *args)

    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "inicio")
    git("switch", "-q", "-c", "feat/t-1")
    git("commit", "-q", "--allow-empty", "-m", "T-1: una")
    git("commit", "-q", "--allow-empty", "-m", "la otra (T-2)")
    git("commit", "-q", "--allow-empty", "-m", "prepara T-3 para luego")
    git("switch", "-q", "main")
    git("merge", "-q", "--no-ff", "feat/t-1", "-m", "Merge pull request #1")
    pr = {
        "number": 1,
        "title": "T-1: una",
        "state": "MERGED",
        "headRefName": "feat/t-1",
        "mergeCommit": {"oid": git("rev-parse", "HEAD")},
        "url": "u",
    }
    datos = git_tareas.collect(
        [("ana/demo", repo)], lambda _: [pr], git_tareas.ids_de(["T-1", "T-2", "T-3"])
    )
    assert {tid for tid, d in datos.items() if d["prs"]} == {"T-1", "T-2"}


def test_una_reabierta_y_antes_aceptada_va_a_revision(cfg: Config, store: Store) -> None:
    _tarea(store, deliverable={"at": ANTES}, veredicto={"accion": "aceptar", "entrega": ANTES})
    assert integradas.pasada(cfg, store, AHORA) == ["T-1"]
    assert "veredicto" not in _data(store)
    assert [e.task for e in revision.pendientes(store).entregas] == ["T-1"]


def test_lo_que_no_se_entrega_tampoco_se_retiene(cfg: Config, store: Store) -> None:
    _tarea(store, owner="yo")
    assert not por_revisar(_data(store))


def test_la_entregada_sin_instalar_se_entrega_al_instalarse_si_la_devuelven(
    cfg: Config, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(integradas, "instalado", lambda: ("ana/demo", "b" * 40))
    dentro = False
    monkeypatch.setattr(integradas, "_contiene", lambda *a: dentro)
    historial = [{"at": "2026-12-01T07:00:00Z", "status": "running"}]
    lane = {"by": "demo-revisor", "entregada": ANTES}
    _tarea(store, lane=lane, timeline=historial)
    integradas.pasada(cfg, store, AHORA)
    assert not _data(store).get("integrada", {}).get("commits")
    devuelta = [*historial, {"at": "2026-12-01T12:30:00Z", "status": "frontier"}]
    version = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    store.update(
        "tasks", "T-1", {"status": "frontier", "lane": None, "timeline": devuelta}, version
    )
    dentro = True
    assert integradas.pasada(cfg, store, AHORA + timedelta(hours=2)) == ["T-1"]


def test_un_chat_viejo_no_acorta_el_margen_de_quien_late_fuera(cfg: Config, store: Store) -> None:
    _tarea(store, lane={"by": "demo-cto", "beatAt": "2026-12-01T11:20:00Z"})
    _run(store, "done")
    assert integradas.pasada(cfg, store, AHORA) == []


def test_lo_que_paro_la_persona_no_se_entrega(cfg: Config, store: Store) -> None:
    _tarea(store)
    _run(store, "stopped")
    assert integradas.pasada(cfg, store, AHORA) == []


def test_una_parada_antigua_no_anula_la_entrega(cfg: Config, store: Store) -> None:
    _tarea(store)
    _run(store, "done")
    store.set("sessions", "s0", {"scope": "demo", "task": "T-1"}, None)
    vieja = {"session": "s0", "status": "stopped", "createdAt": "2026-11-20T09:00:00Z"}
    store.set("runs", "r0", vieja, None)
    assert integradas.pasada(cfg, store, AHORA) == ["T-1"]


def _devuelta(store: Store, **mas: Any) -> None:
    """Devuelta por la revisión a las 09:00, con su commit (de las 08:00) aún sin publicar."""
    historial = [
        {"at": "2026-12-01T07:00:00Z", "status": "running"},
        {"at": "2026-12-01T09:00:00Z", "status": "frontier"},
    ]
    git = {
        "fase": "integrado",
        "directos": [{"repo": "ana/demo", "sha": "a" * 40, "at": "2026-12-01T08:00:00Z"}],
    }
    _tarea(store, **{"status": "frontier", "lane": None, "timeline": historial, "git": git} | mas)


@pytest.mark.parametrize("por_la_cola", [False, True])
def test_devuelta_antes_de_publicarse_se_entrega_al_estar_en_produccion(
    cfg: Config, store: Store, monkeypatch: pytest.MonkeyPatch, por_la_cola: bool
) -> None:
    turno = cola.Turno("a" * 40, "2026-12-01T08:00:00Z", revisado=True, publicado=True)
    monkeypatch.setattr(cola, "turnos", lambda *a: {"T-1": turno} if por_la_cola else {})
    _devuelta(store)
    assert integradas.pasada(cfg, store, AHORA) == ["T-1"]


def test_devuelta_con_el_cambio_ya_en_produccion_no_se_reentrega(cfg: Config, store: Store) -> None:
    _devuelta(store, integrada={"vistos": {"a" * 40: "2026-12-01T08:30:00Z"}})
    assert integradas.pasada(cfg, store, AHORA) == []


def test_se_apunta_cuando_se_ve_en_produccion_aunque_no_toque(
    cfg: Config, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(integradas, "instalado", lambda: ("ana/demo", "b" * 40))
    dentro = False
    monkeypatch.setattr(integradas, "_contiene", lambda *a: dentro)
    _tarea(store, lane={"by": "demo-cto", "beatAt": "2026-12-01T11:50:00Z"})
    integradas.pasada(cfg, store, AHORA)
    assert "integrada" not in _data(store)
    dentro = True
    assert integradas.pasada(cfg, store, AHORA) == []
    assert _data(store)["integrada"]["vistos"] == {"a" * 40: "2026-12-01T12:00:00Z"}


@pytest.mark.parametrize("espera", [{"start": "2026-12-03"}, {"blockedBy": ["T-0"]}])
def test_la_devuelta_que_espera_su_momento_se_entrega_cuando_llega(
    cfg: Config, store: Store, espera: dict[str, Any]
) -> None:
    store.set("tasks", "T-0", {"scope": "demo", "status": "running"}, None)
    _devuelta(store, **espera)
    assert integradas.pasada(cfg, store, AHORA) == []
    store.update("tasks", "T-0", {"status": "done"}, store.get("tasks", "T-0")["version"])  # type: ignore[index]
    assert integradas.pasada(cfg, store, AHORA + timedelta(days=3)) == ["T-1"]


def test_una_reabierta_no_entrega_lo_de_antes_de_cerrarse(cfg: Config, store: Store) -> None:
    historial = [
        {"at": "2026-12-01T07:00:00Z", "status": "running"},
        {"at": "2026-12-01T08:30:00Z", "status": "done"},
        {"at": "2026-12-01T09:00:00Z", "status": "frontier"},
    ]
    _devuelta(store, timeline=historial)
    assert integradas.pasada(cfg, store, AHORA) == []


@pytest.mark.parametrize(
    ("url", "repo"),
    [("file:///tmp/clon", "https://github.com/ana/demo"), ("file:///tmp/clon", None)],
)
def test_sabe_la_version_que_instala_la_cola(
    monkeypatch: pytest.MonkeyPatch, url: str, repo: str | None
) -> None:
    """La cola instala desde un clon local: `direct_url.json` no dice el commit."""
    monkeypatch.setattr(actualizacion, "commit_instalado", lambda: "c" * 40)
    monkeypatch.setattr(actualizacion, "repositorio", lambda: repo or url)
    monkeypatch.setattr(git_tareas, "slug_de", lambda *a: None if repo else "ana/demo")
    assert integradas.instalado() == ("ana/demo", "c" * 40)


def test_la_devuelta_que_se_va_a_entregar_no_se_lanza(cfg: Config, store: Store) -> None:
    """Se retiene desde que se ve su cambio puesto hasta que se entrega; antes y después, no."""
    _devuelta(store, start="2026-12-03")
    assert not integradas.por_entregar_sin_turno(_data(store))
    integradas.pasada(cfg, store, AHORA)
    assert integradas.por_entregar_sin_turno(_data(store))
    assert integradas.pasada(cfg, store, AHORA + timedelta(days=3)) == ["T-1"]
    assert not integradas.por_entregar_sin_turno(_data(store))


@pytest.mark.parametrize(("dada", "entrega"), [("2026-12-01T10:00:00.5Z", ["T-1"]), (ANTES, [])])
def test_la_parada_cuenta_hasta_que_la_vuelve_a_dar(
    cfg: Config, store: Store, dada: str, entrega: list[str]
) -> None:
    _run(store, "stopped")
    doc = store.get("runs", "r1")
    assert doc is not None
    store.update("runs", "r1", {"createdAt": "2026-12-01T09:30:00.000Z"}, doc["version"])
    _tarea(store, dadaAt=dada)
    assert integradas.pasada(cfg, store, AHORA) == entrega


def test_el_commit_que_la_cola_aun_no_ha_puesto_no_se_apunta(
    cfg: Config, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ya está en main (lo ve `git`), pero sin instalar: se entregará al ponerse."""
    turno = cola.Turno("a" * 40, ANTES, revisado=True)
    monkeypatch.setattr(cola, "turnos", lambda *a: {"T-1": turno})
    _tarea(store, lane={"by": "demo-revisor", "entregada": ANTES})
    integradas.pasada(cfg, store, AHORA)
    assert not _data(store).get("integrada", {}).get("commits")


def test_en_una_cerrada_no_se_escribe(cfg: Config, store: Store) -> None:
    _tarea(store, status="done")
    assert integradas.pasada(cfg, store, AHORA) == []
    assert "integrada" not in _data(store)
