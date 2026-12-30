"""El usuario edita sus tareas desde la bandeja: estado, fechas, prioridad, título y texto.

Solo las suyas: ámbito personal o responsable «yo». Las de los agentes siguen siendo de lectura.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja.editar_tarea import NoEsTuya, editar
from bandeja.store import Store, VersionConflict

AHORA = datetime(2026, 11, 23, 23, 30, tzinfo=UTC)  # ya es día 24 en Madrid


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    s.set("scopes", "personal", {"name": "Personal", "type": "personal"}, None)
    s.set("scopes", "proy-a", {"name": "Proyecto A", "type": "company"}, None)
    s.set(
        "tasks",
        "P-1",
        {"title": "Mía", "scope": "personal", "owner": "yo", "status": "frontier"},
        None,
    )
    s.set(
        "tasks",
        "PRA-1",
        {"title": "Del CTO", "scope": "proy-a", "owner": "proy-a-cto", "status": "running"},
        None,
    )
    s.set(
        "tasks",
        "PRA-2",
        {
            "title": "Mía en empresa",
            "scope": "proy-a",
            "owner": "yo",
            "status": "done",
            "doneAt": "2026-11-20T10:00:00Z",
            "doneOn": "2026-11-20",
        },
        None,
    )
    return s


def _data(store: Store, tid: str) -> dict[str, Any]:
    doc = store.get("tasks", tid)
    assert doc is not None
    return doc["data"]


def test_mover_de_dia(store: Store) -> None:
    doc = editar(
        store,
        "P-1",
        if_version=1,
        cambios={"start": "2026-11-25", "due": "2026-11-27"},
        ahora=AHORA,
    )
    assert doc["version"] == 2
    t = _data(store, "P-1")
    assert (t["start"], t["due"]) == ("2026-11-25", "2026-11-27")
    assert t["lastAction"]["by"] == "yo"
    assert t["lastAction"]["at"] == t["updatedAt"] == "2026-11-23T23:30:00Z"
    assert "fechas" in t["lastAction"]["summary"]


def test_quitar_fecha(store: Store) -> None:
    editar(store, "P-1", if_version=1, cambios={"due": "2026-11-27"}, ahora=AHORA)
    editar(store, "P-1", if_version=2, cambios={"due": None}, ahora=AHORA)
    assert "due" not in _data(store, "P-1")


def test_cerrar_pone_doneOn_de_madrid_y_timeline(store: Store) -> None:
    editar(store, "P-1", if_version=1, cambios={"status": "done"}, ahora=AHORA)
    t = _data(store, "P-1")
    assert t["status"] == "done"
    assert t["doneOn"] == "2026-11-24"
    assert t["doneAt"] == "2026-11-23T23:30:00Z"
    assert t["timeline"][-1]["status"] == "done"
    assert t["timeline"][-1]["by"] == "yo"


def test_reabrir_quita_doneOn(store: Store) -> None:
    editar(store, "PRA-2", if_version=1, cambios={"status": "frontier"}, ahora=AHORA)
    t = _data(store, "PRA-2")
    assert t["status"] == "frontier"
    assert "doneOn" not in t and "doneAt" not in t


def test_arrancar_pone_startedAt(store: Store) -> None:
    editar(store, "P-1", if_version=1, cambios={"status": "running"}, ahora=AHORA)
    assert _data(store, "P-1")["startedAt"] == "2026-11-23T23:30:00Z"


def test_resto_de_campos(store: Store) -> None:
    editar(
        store,
        "P-1",
        if_version=1,
        cambios={
            "title": " Nuevo ",
            "desc": "texto",
            "priority": 2,
            "labels": ["a", "b"],
            "later": True,
        },
        ahora=AHORA,
    )
    t = _data(store, "P-1")
    assert (t["title"], t["desc"], t["priority"], t["labels"], t["later"]) == (
        "Nuevo",
        "texto",
        2,
        ["a", "b"],
        True,
    )


def test_tareas_de_agentes_no_se_tocan(store: Store) -> None:
    with pytest.raises(NoEsTuya):
        editar(store, "PRA-1", if_version=1, cambios={"status": "done"}, ahora=AHORA)
    assert _data(store, "PRA-1")["status"] == "running"


def test_version_vieja_es_conflicto(store: Store) -> None:
    with pytest.raises(VersionConflict):
        editar(store, "P-1", if_version=7, cambios={"status": "done"}, ahora=AHORA)


@pytest.mark.parametrize(
    "cambios",
    [
        {},
        {"owner": "proy-a-cto"},
        {"scope": "proy-a"},
        {"status": "hecho"},
        {"due": "27/11/2026"},
        {"start": "2026-11-30", "due": "2026-11-27"},
        {"priority": 9},
        {"priority": True},
        {"priority": 1.0},
        {"labels": [str(i) for i in range(21)]},
        {"title": "  "},
        {"labels": "a"},
        {"later": "sí"},
    ],
)
def test_cambios_invalidos(store: Store, cambios: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        editar(store, "P-1", if_version=1, cambios=cambios, ahora=AHORA)
    assert store.get("tasks", "P-1")["version"] == 1  # type: ignore[index]


def test_no_existe(store: Store) -> None:
    with pytest.raises(KeyError):
        editar(store, "X-9", if_version=1, cambios={"status": "done"}, ahora=AHORA)


def test_startedAt_es_la_primera_vez(store: Store) -> None:
    editar(store, "P-1", if_version=1, cambios={"status": "running"}, ahora=AHORA)
    editar(store, "P-1", if_version=2, cambios={"status": "frontier"}, ahora=AHORA)
    luego = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
    editar(store, "P-1", if_version=3, cambios={"status": "running"}, ahora=luego)
    assert _data(store, "P-1")["startedAt"] == "2026-11-23T23:30:00Z"


def test_etiquetas_largas_se_recortan(store: Store) -> None:
    editar(store, "P-1", if_version=1, cambios={"labels": ["x" * 99, " ", "b"]}, ahora=AHORA)
    assert _data(store, "P-1")["labels"] == ["x" * 40, "b"]


def test_titulo_sin_saltos_de_linea(store: Store) -> None:
    editar(store, "P-1", if_version=1, cambios={"title": "Llamar\n al  banco "}, ahora=AHORA)
    assert _data(store, "P-1")["title"] == "Llamar al banco"


def test_prioridad_de_una_tarea_de_ia_que_espera_al_usuario(store: Store) -> None:
    """Panel «Te esperan a ti»: solo la prioridad, con una pregunta suya abierta."""
    store.update("tasks", "PRA-1", {"question": {"id": "q1", "to": "yo", "text": "¿?"}}, 1)
    editar(store, "PRA-1", if_version=2, cambios={"priority": 1}, ahora=AHORA)
    d = _data(store, "PRA-1")
    assert d["priority"] == 1 and d["status"] == "running"
    assert d["lastAction"]["by"] == "yo" and "prioridad" in d["lastAction"]["summary"]
    with pytest.raises(NoEsTuya):  # el estado sigue siendo de su lane
        editar(store, "PRA-1", if_version=3, cambios={"status": "done"}, ahora=AHORA)
    store.update("tasks", "PRA-1", {"question": {"id": "q1", "to": "yo", "answer": "sí"}}, 3)


def test_la_prioridad_se_cambia_en_cualquier_tarea_y_queda_como_suya(store: Store) -> None:
    editar(store, "PRA-1", if_version=1, cambios={"priority": 3}, ahora=AHORA)
    d = _data(store, "PRA-1")
    assert (d["priority"], d["priorityBy"], d["status"]) == (3, "yo", "running")
    editar(store, "PRA-1", if_version=2, cambios={"priority": None}, ahora=AHORA)
    assert not {"priority", "priorityBy"} & set(_data(store, "PRA-1"))
    with pytest.raises(NoEsTuya):  # con otro campo al lado, no
        editar(store, "PRA-1", if_version=3, cambios={"priority": 1, "due": None}, ahora=AHORA)


def test_cambio_invalido_en_tarea_ajena_es_no_es_tuya(store: Store) -> None:
    """La propiedad se comprueba antes de validar: un PATCH inválido a una tarea de agente no filtra
    errores de validación (revisión)."""
    with pytest.raises(NoEsTuya):
        editar(store, "PRA-1", if_version=1, cambios={"status": "no-existe"}, ahora=AHORA)


def test_cancelar_no_se_hace_desde_aqui_y_una_cancelada_no_se_edita(store: Store) -> None:
    """`cancelled` es un estado válido del modelo, pero tiene su propio botón."""
    with pytest.raises(ValueError, match="propio botón"):
        editar(store, "P-1", if_version=1, cambios={"status": "cancelled"}, ahora=AHORA)
    store.update("tasks", "P-1", {"status": "cancelled"}, 1)
    with pytest.raises(ValueError, match="cancelada"):
        editar(store, "P-1", if_version=2, cambios={"title": "otra"}, ahora=AHORA)
