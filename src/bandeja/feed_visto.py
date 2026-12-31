"""Qué publicaciones del Feed ya vio la persona.

El aviso del móvil, el número del icono y el «(3)» del título cuentan solo lo que no ha visto: algo
que hoy no puede resolver (una acción en el PC, estando fuera) sigue en el Feed, pero no vuelve a
contar. Lo apunta la web cuando la persona está mirando el Feed, y vale para todos sus dispositivos.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from bandeja import i18n
from bandeja.store import Store, VersionConflict

COLECCION, ID = "config", "feed_visto"
CLAVES_MAX = 500  # el Feed no llega a tanto: es un tope para lo que manda la web
CLAVE_MAX = 200  # como las recorta `bandeja.items`


def leer(store: Store) -> list[str]:
    doc = store.get(COLECCION, ID)
    claves = doc["data"].get("claves") if doc else None
    return [k for k in claves if isinstance(k, str)] if isinstance(claves, list) else []


def validas(claves: Any) -> list[str]:
    if not isinstance(claves, list) or len(claves) > CLAVES_MAX:
        raise ValueError(i18n.t("claves inválidas"))
    if not all(isinstance(k, str) and 0 < len(k) <= CLAVE_MAX for k in claves):
        raise ValueError(i18n.t("claves inválidas"))
    return claves


def apuntar(store: Store, claves: list[str], vivas: Collection[str]) -> list[str]:
    """Da por vistas `claves` y devuelve todas las vistas. Solo se recuerda lo que sigue en el Feed
    (`vivas`): una publicación que se va y vuelve («Más tarde») cuenta otra vez como nueva."""
    for _ in range(5):
        doc = store.get(COLECCION, ID)
        antes = leer(store) if doc else []
        ahora = [k for k in dict.fromkeys([*antes, *claves]) if k in vivas]
        if ahora == antes:
            return antes
        try:
            store.set(COLECCION, ID, {"claves": ahora}, doc["version"] if doc else None)
            return ahora
        except VersionConflict:  # otra pestaña apuntó a la vez
            continue
    raise VersionConflict(COLECCION, ID, None)
