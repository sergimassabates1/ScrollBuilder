"""`Store.foto()`: la caché de lectura nunca enseña algo viejo ni deja que se estropee."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja import bandeja
from bandeja.store import Store

AHORA = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


def _poblar(store: Store) -> None:
    store.set(
        "tasks",
        "T-1",
        {
            "title": "Uno",
            "scope": "a",
            "status": "blocked-question",
            "owner": "cto",
            "question": {"to": "yo", "text": "¿A o B?", "options": ["A", "B"]},
        },
        None,
    )
    store.set(
        "tasks",
        "T-2",
        {"title": "Dos", "scope": "a", "status": "pending", "blockedBy": ["T-1"]},
        None,
    )
    pregunta = [
        {
            "question": "¿Sí?",
            "header": "H",
            "desbloquea": "9 tareas",
            "options": [{"label": "Sí"}, {"label": "No"}],
        }
    ]
    store.set(
        "runs",
        "r1",
        {
            "session": "s1",
            "status": "done",
            "endedAt": "2026-12-23T11:00:00Z",
            "steps": [
                {"type": "text", "text": "x" * 1000},
                {"type": "tool", "id": "tool1", "pregunta": pregunta},
            ],
        },
        None,
    )
    store.set(
        "sessions",
        "s1",
        {
            "title": "Una",
            "scope": "a",
            "task": "T-1",
            "preguntaPendiente": {"run": "r1", "tool": "tool1", "at": "2026-12-23T11:00:00Z"},
            "lastRun": {"id": "r1", "endedAt": "2026-12-23T11:00:00Z"},
        },
        None,
    )
    store.set(
        "runs",
        "r2",
        {
            "session": "s2",
            "status": "done",
            "endedAt": "2026-12-23T11:30:00Z",
            "steps": [{"type": "tool", "visual": {"clase": "imagen", "id": "f" * 32}}],
        },
        None,
    )
    store.set(
        "sessions",
        "s2",
        {"title": "Dos", "scope": "a", "lastRun": {"id": "r2", "endedAt": "2026-12-23T11:30:00Z"}},
        None,
    )


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    _poblar(s)
    return s


def _items(s: Store) -> dict[str, Any]:
    return bandeja.items(s, None, AHORA)


def test_la_bandeja_sale_igual_con_foto_y_repetirla_no_la_cambia(store: Store) -> None:
    directa = _items(store)
    assert len(directa["preguntas_chat"]) == 1 and len(directa["visuales_por_juzgar"]) == 1
    for _ in range(2):
        assert _items(store.foto()) == directa
    guardado = json.dumps([store.foto().list("tasks"), store.foto().list("sessions")])
    assert guardado == json.dumps([store.list("tasks"), store.list("sessions")])


def test_ve_lo_que_escribe_otro_proceso(store: Store) -> None:
    store.foto().list("tasks")
    _items(store.foto())
    otro = Store(store.path)  # como `sb tablero`: otra conexión, sin compartir la caché
    otro.update("tasks", "T-2", {"title": "Cambiada"}, 1)
    otro.set("tasks", "T-0", {"title": "Nueva"}, None)
    otro.delete("tasks", "T-1", 1)
    otro.set("tasks", "T-1", {"title": "Renacida"}, None)  # misma versión, otro contenido
    otro.update("runs", "r2", {"steps": []}, 1)
    foto = store.foto()
    assert foto.list("tasks") == store.list("tasks")
    assert [d["id"] for d in foto.list("tasks")] == ["T-0", "T-1", "T-2"]
    t1 = foto.get("tasks", "T-1")
    assert t1 is not None and t1["data"]["title"] == "Renacida"
    assert _items(foto) == _items(store)
    assert _items(foto)["visuales_por_juzgar"] == []


def test_una_base_restaurada_vacia_la_cache(store: Store) -> None:
    store.foto().list("tasks")
    with store._conn() as con:
        con.execute("DELETE FROM changes")
        con.execute("DELETE FROM docs WHERE coll = 'tasks'")
    assert store.foto().list("tasks") == []


def test_solo_relee_las_tareas_que_cambiaron(store: Store, monkeypatch: Any) -> None:
    store.foto().list("tasks")
    monkeypatch.setattr(Store, "_leer", lambda *a, **k: pytest.fail("releyó la colección entera"))
    store.update("tasks", "T-2", {"title": "Otra"}, 1)
    assert [d["data"]["title"] for d in store.foto().list("tasks")] == ["Uno", "Otra"]
