"""La ficha de cada proyecto de la config (`scopes/<id>`): la que leen las vistas del tablero.

La config dice qué proyectos hay; la web y lo demás pintan `scopes`. Al arrancar y al añadir uno
desde la web se ponen de acuerdo, así que valen los añadidos antes y los escritos a mano. No se
usa cuando los proyectos son solo los del tablero (`AjustesProyecto.solo_tablero`).

`deConfig` guarda el nombre que se copió: si en el tablero se cambia otro, manda ese. Un proyecto
que sale de la config pierde su ficha, o queda `fuera` (no se enseña) si alguien le añadió algo.
"""

from __future__ import annotations

import contextlib

from bandeja.circulo import COLORES
from bandeja.config import Config
from bandeja.store import DELETE, Store, VersionConflict

MARCA = "deConfig"
# Lo que pone esta copia, y lo que ponía antes de ella guardar la identidad desde Ajustes.
_PUESTO = {"name", "color", MARCA, "fuera"}
_DE_AJUSTES = {"name", "identidad", "origen", "tipo", "unidoA", "lastAction"}


def _intacta(datos: dict[str, object]) -> bool:
    return MARCA in datos and datos.keys() <= _PUESTO and datos.get("name") == datos[MARCA]


def intactas(store: Store) -> dict[str, int]:
    """Las que nadie ha tocado, con su versión: un volcado importado puede sustituirlas."""
    return {d["id"]: d["version"] for d in store.list("scopes") if _intacta(d["data"])}


def _sin_quitar(datos: dict[str, object]) -> dict[str, object]:
    """Lo que borra la marca de quitado de una ficha, si la tiene."""
    if "quitado" not in datos or "fuera" not in datos:
        return {}
    return {"fuera": {DELETE: True}, "quitado": {DELETE: True}}


def desmarcar(store: Store, cfg: Config) -> None:
    """Con los proyectos del tablero, que no se sincronizan: un corte al recuperar uno deja la
    ficha marcada con el proyecto ya en la config."""
    for doc in store.list("scopes"):
        if doc["id"] in cfg.scopes and (cambios := _sin_quitar(doc["data"])):
            with contextlib.suppress(VersionConflict):
                store.update("scopes", doc["id"], cambios, doc["version"])


def sincronizar(store: Store, cfg: Config) -> None:
    docs = {d["id"]: d for d in store.list("scopes")}
    # Si otro escribe a la vez, manda lo suyo: se vuelve a mirar al siguiente arranque.
    for i, (sid, sc) in enumerate(cfg.scopes.items()):
        color = COLORES[i % len(COLORES)]  # el que ya le daba el círculo
        doc = docs.get(sid)
        with contextlib.suppress(VersionConflict, ValueError):  # un id que el store no admite
            if doc is None:
                store.set("scopes", sid, {"name": sc.name, "color": color, MARCA: sc.name}, None)
                continue
            datos = doc["data"]
            cambios: dict[str, object] = {}
            if vuelve := _sin_quitar(datos):  # vuelve a estar en la config
                cambios = vuelve
            elif MARCA in datos:
                if datos.get("name") == datos[MARCA] and sc.name != datos[MARCA]:
                    cambios = {"name": sc.name, MARCA: sc.name}
                if "fuera" in datos:
                    cambios["fuera"] = {DELETE: True}
            elif datos.keys() <= _DE_AJUSTES:  # la marca es la config: un nombre distinto manda
                cambios = {"color": color, MARCA: sc.name}
                if not datos.get("name"):
                    cambios["name"] = sc.name
            if cambios:
                store.update("scopes", sid, cambios, doc["version"])
    for sid, doc in docs.items():
        datos = doc["data"]
        if sid in cfg.scopes or datos.get("fuera") is True:
            continue
        # Se quitó desde la app y su ficha no se llegó a marcar.
        if cfg.quitados and sid in cfg.quitados:
            with contextlib.suppress(VersionConflict):
                store.update("scopes", sid, {"fuera": True, "quitado": ""}, doc["version"])
            continue
        if MARCA not in datos:
            continue
        with contextlib.suppress(VersionConflict):
            if _intacta(datos):
                store.delete("scopes", sid, doc["version"])
            else:
                store.update("scopes", sid, {"fuera": True}, doc["version"])
