"""Bloquear el lanzamiento de tareas nuevas, de todo o de algunos proyectos.

Vive en `config/bloqueos`: `{todo, scopes, at, by, lastAction}`. Bloquear no para lo que ya corre
(para eso está `bandeja.pausas`): solo hace que el lanzador no arranque tareas nuevas de lo
bloqueado. Las revisiones de entregas siguen, porque cierran trabajo. El lanzador lo lee en cada
pasada, así que se levanta sin reiniciar nada.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from bandeja import i18n
from bandeja.linea import iso
from bandeja.store import Doc, Store, VersionConflict

COLECCION = "config"
DOC = "bloqueos"
MOTIVO = "en pausa: no empiezan tareas nuevas"


@dataclass(frozen=True)
class Bloqueos:
    todo: bool = False
    scopes: frozenset[str] = field(default_factory=frozenset)

    def bloquea(self, scope: str) -> bool:
        return self.todo or scope in self.scopes

    def to_dict(self) -> dict[str, Any]:
        return {"todo": self.todo, "scopes": sorted(self.scopes)}


def leer(store: Store) -> Bloqueos:
    """Lo bloqueado ahora. Un documento ilegible no bloquea nada (el lanzador no se para por él)."""
    doc = store.get(COLECCION, DOC)
    datos = doc["data"] if doc else {}
    scopes = datos.get("scopes")
    lista = [s for s in scopes if isinstance(s, str) and s] if isinstance(scopes, list) else []
    return Bloqueos(datos.get("todo") is True, frozenset(lista))


def _validar(cambios: dict[str, Any], conocidos: set[str]) -> tuple[bool | None, list[str] | None]:
    """`todo` y `scopes` pedidos (None = no se tocan). `ValueError` con el motivo si no valen."""
    if not isinstance(cambios, dict) or not ({"todo", "scopes"} & set(cambios)):
        raise ValueError(i18n.t("Hay que indicar `todo` o `scopes`"))
    desconocidos = sorted(set(cambios) - {"todo", "scopes"})
    if desconocidos:
        raise ValueError(i18n.t("Campo desconocido: {0}").format(", ".join(desconocidos)))
    todo = cambios.get("todo")
    if "todo" in cambios and not isinstance(todo, bool):
        raise ValueError(i18n.t("`todo` tiene que ser verdadero o falso: {0}").format(repr(todo)))
    scopes = cambios.get("scopes")
    if "scopes" in cambios:
        if not isinstance(scopes, list) or not all(isinstance(s, str) for s in scopes):
            raise ValueError(i18n.t("`scopes` tiene que ser una lista de proyectos"))
        for s in scopes:
            if s not in conocidos:
                raise ValueError(i18n.t("Proyecto desconocido: {0}").format(s))
        scopes = sorted(set(scopes))
    return todo, scopes


def _resumen(antes: Bloqueos, ahora: Bloqueos) -> str:
    if ahora.todo != antes.todo:
        return "bloqueado todo" if ahora.todo else "levantado el bloqueo de todo"
    nuevos = sorted(ahora.scopes - antes.scopes)
    quitados = sorted(antes.scopes - ahora.scopes)
    partes = ([f"bloqueados {', '.join(nuevos)}"] if nuevos else []) + (
        [f"levantado {', '.join(quitados)}"] if quitados else []
    )
    return "; ".join(partes) or "sin cambios"


def guardar(
    store: Store, cambios: dict[str, Any], ahora: datetime, by: str, conocidos: Iterable[str]
) -> Doc:
    """Escribe `todo` y/o `scopes` (lo que no se pide se queda) con `if_version`. `ValueError` con
    el motivo en español si no vale (`conocidos`: los proyectos que se pueden bloquear);
    `VersionConflict` si otro escribió entre medias dos veces."""
    todo, scopes = _validar(cambios, set(conocidos))
    for intento in (1, 2):
        previo = store.get(COLECCION, DOC)
        antes = leer(store)
        nuevo = Bloqueos(
            antes.todo if todo is None else todo,
            antes.scopes if scopes is None else frozenset(scopes),
        )
        datos = {
            **nuevo.to_dict(),
            "at": iso(ahora),
            "by": by,
            "lastAction": {"at": iso(ahora), "by": by, "summary": _resumen(antes, nuevo)},
        }
        try:
            if previo is None:
                return store.set(COLECCION, DOC, datos, None)
            return store.update(COLECCION, DOC, datos, previo["version"])
        except VersionConflict:
            if intento == 2:
                raise
    raise AssertionError("inalcanzable")
