"""Automáticas, mensajes del usuario y lo visto, en el núcleo."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from bandeja import sesiones
from bandeja.store import Store

AHORA = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def _run(store: Store, rid: str, sid: str, at: str, display: str) -> None:
    store.set(
        "runs", rid, {"session": sid, "createdAt": at, "display": display, "prompt": display}, None
    )


def test_marcar_auto_y_del_usuario(store: Store) -> None:
    store.set("sessions", "s", {"title": "Triaje", "hiddenAt": "2026-11-22T00:00:00Z"}, None)
    sesiones.marcar_auto(store, "s")
    sesiones.marcar_auto(store, "no-existe")  # es un aviso: no rompe el lanzamiento
    assert store.get("sessions", "s")["data"]["auto"] is True
    sesiones.del_usuario(store, "s", AHORA)
    d = store.get("sessions", "s")["data"]
    assert d["usuarioAt"] == "2026-11-23T12:00:00Z" and "hiddenAt" not in d
    sesiones.del_usuario(store, "no-existe", AHORA)


def test_marcar_vistas_solo_avanza(store: Store) -> None:
    store.set("sessions", "s", {"seenAt": "2026-11-23T10:00:00Z"}, None)
    assert sesiones.marcar_vistas(store, {"s": "2026-11-23T09:00:00Z"}, AHORA) == 0
    assert (
        sesiones.marcar_vistas(
            store, {"s": "2026-11-23T11:00:00.500Z", "x": "2026-11-23T11:00:00Z"}, AHORA
        )
        == 1
    )
    assert store.get("sessions", "s")["data"]["seenAt"] == "2026-11-23T11:00:00.500Z"
    with pytest.raises(ValueError):
        sesiones.marcar_vistas(store, {"s": "mañana"}, AHORA)
    with pytest.raises(ValueError):
        sesiones.marcar_vistas(store, {"s": "2026-11-23T13:00:00Z", "t": 123}, AHORA)
    # lote inválido: no se escribe nada
    assert store.get("sessions", "s")["data"]["seenAt"] == "2026-11-23T11:00:00.500Z"


def test_migrar_las_de_antes(store: Store) -> None:
    viejo = {"status": "done", "endedAt": "2026-11-10T10:00:00Z"}
    reciente = {"status": "done", "endedAt": "2026-11-23T10:00:00Z"}
    store.set("sessions", "triaje", {"title": "Triaje 2026-11-23 08:31", "lastRun": reciente}, None)
    store.set("sessions", "tocada", {"title": "Triaje 2026-11-10", "lastRun": viejo}, None)
    store.set("sessions", "lanzada", {"title": "PRA-1 · x", "launcher": True}, None)
    store.set("sessions", "revision", {"title": "Revisión PRA-1", "review": "PRA-1"}, None)
    store.set("sessions", "orq", {"title": "Orquestador", "orquestador": True}, None)
    store.set(
        "sessions",
        "mia",
        {"title": "Hola", "lastRun": viejo, "seenAt": "2026-11-11T00:00:00Z"},
        None,
    )
    store.set("sessions", "ya", {"title": "Nueva", "auto": False}, None)
    _run(store, "r1", "triaje", "2026-11-23T08:31:00Z", "Ronda de triaje")
    _run(store, "r2", "tocada", "2026-11-10T09:00:00Z", "Ronda de triaje")
    _run(store, "r3", "tocada", "2026-11-10T09:30:00Z", "¿por qué paraste?")
    _run(store, "r4", "orq", "2026-11-23T08:00:00Z", "Resumen de la semana")
    _run(store, "r5", "mia", "2026-11-10T09:00:00Z", "Hola")

    assert sesiones.migrar(store, AHORA) == 6
    d = {doc["id"]: doc["data"] for doc in store.list("sessions")}
    assert d["triaje"]["auto"] is True and "usuarioAt" not in d["triaje"]
    assert "seenAt" not in d["triaje"]  # reciente: lo deciden los dispositivos al subir lo suyo
    assert d["tocada"]["auto"] is True and d["tocada"]["usuarioAt"] == "2026-11-10T09:30:00Z"
    assert d["tocada"]["seenAt"] == "2026-11-10T10:00:00Z"  # hace más de un día: visto
    assert d["lanzada"]["auto"] is True and d["revision"]["auto"] is True
    assert d["orq"]["auto"] is False and d["mia"]["auto"] is False
    assert d["mia"]["seenAt"] == "2026-11-11T00:00:00Z"  # no se pisa lo que ya había
    assert sesiones.migrar(store, AHORA) == 0  # una sola vez


def test_marcar_vistas_no_pasa_del_final(store: Store) -> None:
    # Una fecha futura no deja la conversación sin avisar para siempre.
    store.set(
        "sessions",
        "c",
        {"lastRun": {"status": "done", "endedAt": "2026-11-23T10:00:00.123Z"}},
        None,
    )
    store.set("sessions", "d", {}, None)
    assert (
        sesiones.marcar_vistas(
            store, {"c": "9999-12-31T00:00:00Z", "d": "9999-12-31T00:00:00Z"}, AHORA
        )
        == 2
    )
    assert store.get("sessions", "c")["data"]["seenAt"] == "2026-11-23T10:00:00.123Z"
    assert store.get("sessions", "d")["data"]["seenAt"] == "2026-11-23T12:00:00Z"
