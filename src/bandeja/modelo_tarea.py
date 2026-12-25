"""Con qué modelo trabaja cada tarea automática (`config/modelo-tarea`, cerrado a
`bandeja tablero`).

Sin nada elegido manda Ajustes, en Modelos, por tipo de tarea. La persona puede fijar el modelo de
una tarea desde su ficha y, aparte, pedir que una tarea que no quedó cerrada se vuelva a intentar
con Opus: apagado de serie y con un máximo de veces por semana, porque gasta bastante más.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from bandeja import i18n, modelos, uso
from bandeja.store import Store, VersionConflict

COLECCION = "config"
DOC = "modelo-tarea"
VECES = (0, 1, 3, 5)  # subidas por semana; 0, apagado
BARATOS = ("haiku", "sonnet")
CARO = "opus"


@dataclass(frozen=True)
class Eleccion:
    tareas: Mapping[str, str]
    veces: int = 0


def leer(store: Store) -> Eleccion:
    """Lo guardado; lo que falte o no valga, lo de serie."""
    doc = store.get(COLECCION, DOC)
    datos = doc["data"] if doc else {}
    tareas = datos.get("tareas")
    veces = datos.get("veces")
    return Eleccion(
        {
            str(k): v
            for k, v in (tareas.items() if isinstance(tareas, dict) else ())
            if isinstance(v, str) and v in modelos.MODELOS
        },
        veces if type(veces) is int and veces in VECES else 0,
    )


def _guardar(
    store: Store, *, tid: str = "", modelo: str | None = None, veces: int | None = None
) -> None:
    for intento in range(5):
        doc = store.get(COLECCION, DOC)
        previo = leer(store)
        tareas = dict(previo.tareas)
        if tid:
            if modelo is None:
                tareas.pop(tid, None)
            else:
                tareas[tid] = modelo
        datos = {"tareas": tareas, "veces": previo.veces if veces is None else veces}
        try:
            store.set(COLECCION, DOC, datos, doc["version"] if doc else None)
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
    _guardar(store, tid=tid, modelo=modelo)


def fijar_veces(store: Store, veces: Any) -> None:
    if type(veces) is not int or veces not in VECES:
        raise ValueError("veces: 0, 1, 3 o 5")
    _guardar(store, veces=veces)


def de_serie(store: Store, task: Mapping[str, Any]) -> tuple[str, str]:
    """El tipo de una tarea y el modelo que le tocaría sin elegir nada."""
    tipo = modelos.tipo_de_tarea(task, str(task.get("tamano") or "") or None)
    return tipo, modelos.modelo_de_tipo(store, tipo, str(task["scope"]))


def para(
    store: Store,
    task: Mapping[str, Any],
    *,
    fallo: bool,
    ya_subio: bool,
    subidas: int,
    ahora: datetime,
) -> tuple[str, str, bool]:
    """`(tipo, modelo, subida)` del siguiente lanzamiento. `fallo`: el último intento acabó mal o
    lo devolvió la revisión; `ya_subio`: la tarea ya gastó su subida (una por tarea: otra la pide
    la persona fijando el modelo); `subidas`: las de esta semana. Lo que la persona eligió para la
    tarea no se cambia. Con Opus sin cuota no se sube."""
    tipo, serie = de_serie(store, task)
    eleccion = leer(store)
    if propio := eleccion.tareas.get(str(task["id"])):
        return tipo, propio, False
    sube = (
        fallo
        and not ya_subio
        and subidas < eleccion.veces
        and serie in BARATOS
        and not uso.agotado(store, CARO, ahora)
    )
    return tipo, CARO if sube else serie, sube
