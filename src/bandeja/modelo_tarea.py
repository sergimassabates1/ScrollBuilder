"""Con qué modelo trabaja cada tarea automática (`config/modelo-tarea`, cerrado a
`bandeja tablero`).

Sin nada elegido manda Ajustes, en Modelos, por tipo de tarea. La persona puede fijar el modelo de
una tarea desde su ficha.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from bandeja import i18n, modelos
from bandeja.store import Store, VersionConflict

COLECCION = "config"
DOC = "modelo-tarea"


@dataclass(frozen=True)
class Eleccion:
    tareas: Mapping[str, str]


def leer(store: Store) -> Eleccion:
    """Lo guardado; lo que falte o no valga, lo de serie."""
    doc = store.get(COLECCION, DOC)
    tareas = (doc["data"] if doc else {}).get("tareas")
    return Eleccion(
        {
            str(k): v
            for k, v in (tareas.items() if isinstance(tareas, dict) else ())
            if isinstance(v, str) and v in modelos.MODELOS
        }
    )


def _guardar(store: Store, tid: str, modelo: str | None) -> None:
    for intento in range(5):
        doc = store.get(COLECCION, DOC)
        tareas = dict(leer(store).tareas)
        if modelo is None:
            tareas.pop(tid, None)
        else:
            tareas[tid] = modelo
        try:
            store.set(COLECCION, DOC, {"tareas": tareas}, doc["version"] if doc else None)
            return
        except VersionConflict:
            if intento == 4:
                raise


def fijar(store: Store, tid: str, modelo: Any) -> None:
    """El modelo de una tarea; None vuelve a lo de Ajustes. KeyError si la tarea no existe."""
    if modelo is not None and (not isinstance(modelo, str) or modelo not in modelos.MODELOS):
        raise ValueError(i18n.t("modelo desconocido"))
    if store.get("tasks", tid) is None:
        raise KeyError(tid)
    _guardar(store, tid, modelo)


def de_serie(store: Store, task: Mapping[str, Any]) -> tuple[str, str]:
    """El tipo de una tarea y el modelo que le tocaría sin elegir nada."""
    tipo = modelos.tipo_de_tarea(task, str(task.get("tamano") or "") or None)
    return tipo, modelos.modelo_de_tipo(store, tipo, str(task["scope"]))


def para(store: Store, task: Mapping[str, Any]) -> tuple[str, str]:
    """`(tipo, modelo)` del siguiente lanzamiento: el que la persona fijó para la tarea o el de
    Ajustes."""
    tipo, serie = de_serie(store, task)
    return tipo, leer(store).tareas.get(str(task["id"])) or serie
