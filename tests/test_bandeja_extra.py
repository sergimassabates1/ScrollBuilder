"""Las tareas que cuelgan de una pregunta de la bandeja: el contador y los días los pone el
código desde `blockedBy`, nunca el modelo. Salían solo en los tests del viejo núcleo."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from bandeja import bandeja
from bandeja.store import Store

AHORA = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
TARJETA = [{"question": "¿Qué color?", "header": "Color", "multiSelect": False, "options": []}]


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def _chat(store: Store, sid: str, scope: str, tool: str, at: str, titulo: str = "Charla") -> None:
    store.set("sessions", sid, {"scope": scope, "title": titulo, "createdAt": at}, None)
    store.set(
        "runs",
        f"run-{sid}",
        {"session": sid, "status": "done", "steps": [{"id": tool, "pregunta": TARJETA}]},
        None,
    )
    doc = store.get("sessions", sid)
    assert doc is not None
    pend = {"run": f"run-{sid}", "tool": tool, "at": at}
    store.update("sessions", sid, {"preguntaPendiente": pend}, doc["version"])


def test_la_pregunta_trae_las_tareas_que_cuelgan_de_la_decision_del_tablero(store: Store) -> None:
    # El contador y los días los pone el código desde `blockedBy`, nunca el modelo.
    store.set("tasks", "T-121", {"scope": "web", "status": "blocked-question"}, None)
    store.set("tasks", "T-122", {"status": "pending", "blockedBy": ["T-121"], "title": "A"}, None)
    store.set("tasks", "T-123", {"status": "frontier", "blockedBy": ["T-9", "T-121"]}, None)
    store.set("tasks", "T-124", {"status": "done", "blockedBy": ["T-121"]}, None)  # ya hecha
    store.set("tasks", "T-125", {"status": "pending", "blockedBy": ["T-1"]}, None)  # otra
    pregunta = [
        {
            "question": "¿Probamos?",
            "header": "Kit",
            "desbloquea": "Las 5 tareas de pruebas y 2 pasos más.",
            "options": [{"label": "A"}, {"label": "B"}],
        }
    ]
    _chat(store, "s1", "web", "t1", "2026-11-17T09:00:00Z")
    run = store.get("runs", "run-s1")
    assert run is not None
    store.update("runs", "run-s1", {"steps": [{"id": "t1", "pregunta": pregunta}]}, run["version"])
    doc = store.get("sessions", "s1")
    assert doc is not None
    store.update("sessions", "s1", {"task": "T-121"}, doc["version"])
    ahora = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)
    (p,) = bandeja.items(store, None, ahora)["preguntas_chat"]
    assert [t["id"] for t in p["colgadas"]] == ["T-122", "T-123"]
    assert p["colgadas"][0]["title"] == "A" and p["diasEsperando"] == 3
    # El modelo dijo «5 tareas» y el tablero dice 2: gana el tablero; «2 pasos» no es de tareas.
    assert p["questions"][0]["desbloquea"] == "Las tareas de pruebas y 2 pasos más."


def test_una_pregunta_sin_tarea_no_lleva_tareas_colgadas(store: Store) -> None:
    _chat(store, "s1", "web", "t1", "2026-11-17T09:00:00Z")
    (p,) = bandeja.items(store, None, AHORA)["preguntas_chat"]
    assert p["colgadas"] == []


def test_con_mas_tareas_que_el_tope_el_conteo_es_el_real_y_la_lista_se_recorta(
    store: Store,
) -> None:
    # Se cuenta antes de recortar; «25 tareas» sigue siendo cierto aunque se vean 20.
    store.set("tasks", "T-121", {"scope": "web", "status": "blocked-question"}, None)
    n = bandeja.COLGADAS_MAX + 5
    for i in range(n):
        store.set("tasks", f"T-{200 + i}", {"status": "pending", "blockedBy": ["T-121"]}, None)
    pregunta = [
        {
            "question": "¿Probamos?",
            "header": "Kit",
            "desbloquea": f"Las {n} tareas de pruebas.",
            "options": [{"label": "A"}, {"label": "B"}],
        }
    ]
    _chat(store, "s1", "web", "t1", "2026-11-17T09:00:00Z")
    run = store.get("runs", "run-s1")
    assert run is not None
    store.update("runs", "run-s1", {"steps": [{"id": "t1", "pregunta": pregunta}]}, run["version"])
    doc = store.get("sessions", "s1")
    assert doc is not None
    store.update("sessions", "s1", {"task": "T-121"}, doc["version"])
    (p,) = bandeja.items(store, None, AHORA)["preguntas_chat"]
    assert len(p["colgadas"]) == bandeja.COLGADAS_MAX
    assert p["colgadasTotal"] == n
    assert p["questions"][0]["desbloquea"] == f"Las {n} tareas de pruebas."  # no se quita el número
