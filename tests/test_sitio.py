"""Que habiendo sitio no quede nada parado sin motivo (SB-917)."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from test_automaticas import Mundo, _iso, _mundo

from bandeja import cola, directo_web, integradas, sitio
from bandeja.cli import main

SHA = "a" * 40
REV = "REV-aaaaaaaa"


@pytest.fixture
def m(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mundo:
    monkeypatch.setattr(integradas, "instalado", lambda: None)
    mundo = _mundo(tmp_path)
    mundo.uso()
    return mundo


def _objetivo(m: Mundo, gid: str) -> None:
    datos = {"scope": "web", "type": "goal", "status": "activo", "title": f"Meta {gid}"}
    m.store.set("goals", gid, datos, None)


def _foco(m: Mundo, *goals: str) -> None:
    for g in goals:
        _objetivo(m, g)
    datos = {"scope": "web", "tipo": "foco", "objetivos": list(goals), "cita": "solo esto"}
    m.store.set("directivas", "d1", datos, None)


def _en_cola(m: Mundo, sha: str = SHA, tarea: str = "") -> cola.Cola:
    """El commit que pidió un chat (no una conversación del lanzador)."""
    c = cola.Cola(m.nucleo.cfg, m.store)
    c.poner("web", encendida=True)
    c._hacer(
        "INSERT INTO cambios(pid, sha, autor, titulo, tarea, revisor, estado, motivo, at)"
        " VALUES('web', ?, 'un-chat', 'arreglo', ?, '', ?, '', ?)",
        *(sha, tarea, cola.ESPERANDO, _iso(m.ahora)),
    )
    return c


# --- 1. lo que espera revisión -------------------------------------------------------------------


def test_un_commit_de_un_chat_sin_revision_lanza_la_suya(m: Mundo) -> None:
    m.encender("web")
    _en_cola(m)
    m.pasada(5)
    assert m.store.get("tasks", REV) is None  # margen para que el chat busque quien lo revise
    m.pasada(10)
    assert m.sesiones("task") == [REV]
    assert SHA in m.datos(REV)["desc"]


def test_una_devuelta_que_aun_no_se_puede_entregar_no_deja_su_commit_sin_revisor(
    m: Mundo,
) -> None:
    """Si falla, la entrega sola la aplaza (espera a otra tarea), nadie más pide la revisión y el
    commit se queda en la cola."""
    antes = _iso(m.ahora - timedelta(hours=1))
    m.tarea("B-1", owner="yo")
    historia = [{"at": antes, "status": s} for s in ("running", "frontier")]
    m.tarea("A-1", timeline=historia, blockedBy=["B-1"])
    chat = {"scope": "web", "owner": "web-cto", "launcher": "automaticas", "createdAt": antes}
    m.store.set("sessions", "un-chat", chat, None)
    m.encender("web")
    _en_cola(m, tarea="A-1")
    m.pasada(15)
    assert m.store.get("tasks", REV) is not None


def test_contestada_la_cola_la_revision_se_cierra_y_no_se_repite(m: Mundo) -> None:
    m.encender("web")
    c = _en_cola(m)
    m.pasada(15)
    c.revisar("web", SHA, "otra-conversacion", False, "falta un test")
    m.acabar()
    m.pasada(60)
    assert m.datos(REV)["status"] == "done"
    m.pasada(60)
    assert m.sesiones("task") == [REV] and m.sesiones("review") == []


def test_con_una_tarea_de_revision_abierta_no_se_crea_otra(m: Mundo) -> None:
    m.encender("web")
    m.tarea("A-9", kind="review", desc=f"Revisa {SHA[:8]}", later=True)
    _en_cola(m)
    m.pasada(30)
    assert m.store.get("tasks", REV) is None


def test_la_entrega_sola_no_pide_una_segunda_revision(m: Mundo) -> None:
    m.encender("web")
    m.tarea("T-1", status="running", lane={"by": "claude (chat)", "beatAt": _iso(m.ahora)})
    _en_cola(m, tarea="T-1")
    m.pasada(15)
    assert m.store.get("tasks", REV) is not None
    m.pasada(120)
    assert integradas.pasada(m.nucleo.cfg, m.store, m.ahora) == []


def test_sustituido_por_otro_se_cancela_su_revision(m: Mundo) -> None:
    m.tarea("T-1", later=True)
    m.encender("web")
    _en_cola(m, tarea="T-1")
    m.pasada(15)
    m.acabar("stopped")
    _en_cola(m, sha="b" * 40, tarea="T-1")
    m.pasada(15)
    assert m.datos(REV)["status"] == "cancelled"
    assert m.store.get("tasks", "REV-bbbbbbbb") is not None


def test_proyecto_apagado_no_crea_nada(m: Mundo) -> None:
    m.encender("blog")
    _en_cola(m)
    m.pasada(30)
    assert m.store.get("tasks", REV) is None


# --- 2. soltar lo que ya no espera ---------------------------------------------------------------


@pytest.mark.parametrize(
    "otra",
    [
        {"status": "done"},
        {"status": "cancelled"},
        {"status": "running", "kind": "review", "lane": {"entregada": "2026-12-23T11:00:00Z"}},
    ],
)
def test_se_suelta_sola(m: Mundo, otra: dict[str, Any]) -> None:
    m.encender("web")
    m.tarea("A-1", **otra)
    m.tarea("A-2", status="pending", blockedBy=["A-1"])
    sitio.soltar(m.store, {"web"}, m.ahora)
    assert m.datos("A-2")["status"] == "frontier"


@pytest.mark.parametrize(
    "otra",
    [
        {"status": "running"},
        {"status": "failed"},
        {
            "status": "cancelled",
            "cancelada": {"dependientes": {"accion": "mantener", "ids": ["A-2"]}},
        },
    ],
)
def test_no_se_suelta(m: Mundo, otra: dict[str, Any]) -> None:
    m.tarea("A-1", **otra)
    m.tarea("A-2", status="pending", blockedBy=["A-1"])
    assert not sitio.soltar(m.store, {"web"}, m.ahora)
    assert m.datos("A-2")["blockedBy"] == ["A-1"]


# --- 3. objetivo al crear ------------------------------------------------------------------------


def _crear(m: Mundo, monkeypatch: pytest.MonkeyPatch, **datos: Any) -> dict[str, Any]:
    monkeypatch.setattr("bandeja.cli_tablero.db_path", lambda: m.store.path)
    tarea = {"scope": "web", "owner": "web", "status": "frontier", "title": "Nueva", **datos}
    orden = ["tablero", "set", "--coll", "tasks", "--id", "N-1", "--data", json.dumps(tarea)]
    assert main(orden) == 0
    return m.datos("N-1")


def test_hereda_el_objetivo_de_su_madre(m: Mundo, monkeypatch: pytest.MonkeyPatch) -> None:
    _foco(m, "g1")
    m.tarea("A-1", goal="g1")
    assert _crear(m, monkeypatch, **{"from": "A-1"})["goal"] == "g1"


def test_sin_madre_avisa_a_quien_la_crea(
    m: Mundo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _foco(m, "g1")
    assert "goal" not in _crear(m, monkeypatch)
    assert "N-1: su proyecto está centrado en g1" in capsys.readouterr().err


# --- 4. por qué hay sitio libre ------------------------------------------------------------------


def test_en_directo_dice_el_sitio_y_los_motivos(m: Mundo) -> None:
    _foco(m, "g1")
    m.tarea("A-1")
    m.tarea("A-2", later=True)
    m.encender("web", a_la_vez=3)
    assert directo_web._por_que(m.nucleo, m.ahora)["motivo"] == (
        "Sitio libre para 3. No hay tareas listas: 1 aparcada · 1 fuera del foco."
    )


def _avisos(m: Mundo) -> list[str]:
    return [
        d["data"]["title"] for d in m.store.list("tasks") if d["data"].get("kind") == "recordatorio"
    ]


def test_avisa_una_vez_si_lo_que_queda_depende_del_foco(m: Mundo) -> None:
    _foco(m, "g1")
    m.tarea("A-1")
    m.encender("web")
    m.pasada()
    assert _avisos(m) == []  # aún no ha durado
    m.pasada(20)
    m.pasada(60)
    assert len(_avisos(m)) == 1


def test_no_avisa_de_lo_que_la_persona_aparco(m: Mundo) -> None:
    m.tarea("A-1", later=True)
    m.encender("web")
    m.pasada()
    m.pasada(60)
    assert _avisos(m) == []


@pytest.mark.parametrize("freno", ["cupo", "apagadas"])
def test_tras_un_freno_el_aviso_de_foco_vuelve_a_esperar_15_minutos(m: Mundo, freno: str) -> None:
    """Si falla, lo de antes del freno cuenta como duración y el aviso sale al minuto."""
    _foco(m, "g1")
    m.tarea("A-1")
    m.encender("web")
    m.pasada()
    if freno == "cupo":
        m.semana = 0.99
    else:
        m.encender()
    m.pasada(20)
    m.semana = 0.1
    m.encender("web")
    m.pasada()
    assert _avisos(m) == []
    m.pasada(16)
    assert len(_avisos(m)) == 1
