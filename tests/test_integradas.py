"""Lo ya fusionado e instalado se entrega solo, una vez, y no vuelve a la cola sin revisión."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import ciclo, git_tareas, integradas, revision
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
    _tarea(store, "T-2", status="frontier", lane=None, timeline=despues)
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


def test_la_entregada_sin_instalar_queda_apuntada(
    cfg: Config, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(integradas, "instalado", lambda: ("ana/demo", "b" * 40))
    monkeypatch.setattr(integradas, "_contiene", lambda *a: False)
    _tarea(store, lane={"by": "demo-revisor", "entregada": ANTES})
    integradas.pasada(cfg, store, AHORA)
    assert _data(store)["integrada"]["commits"] == ["a" * 40]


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
