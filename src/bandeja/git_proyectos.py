"""Permisos de GitHub por proyecto guardados en el store, encima de la config.

El fichero de configuración puede ir versionado en una copia desplegada: la web no lo escribe nunca
(un cambio dejaría el árbol sucio). Lo que el usuario cambia en Ajustes del proyecto vive en
`config/git`: `{"proyectos": {scope: {push?, pr?, merge?, remote?}}}` con su
versión. Los permisos de un run son: estándar de la config, override del proyecto en la config y,
encima, el override del store (`efectivo`); se calculan en cada run, así que un cambio vale desde
el siguiente sin reiniciar la bandeja.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from bandeja import i18n
from bandeja.config import Config, GitPermisos, GitPermisosParcial
from bandeja.store import Doc, Store, VersionConflict

COLECCION = "config"
DOC_ID = "git"
CAMPOS = ("push", "pr", "merge", "remote")
_SCOPE_OK = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$")


def _doc(store: Store) -> Doc | None:
    return store.get(COLECCION, DOC_ID)


def _validos(override: Any) -> dict[str, Any]:
    """Solo lo que vale; un valor roto en el store no tumba un lanzamiento."""
    if not isinstance(override, dict):
        return {}
    try:
        return GitPermisosParcial(**{k: v for k, v in override.items() if k in CAMPOS}).model_dump(
            exclude_none=True
        )
    except ValueError:
        return {}


def leer(store: Store) -> dict[str, Any]:
    doc = _doc(store)
    data = doc["data"] if doc else {}
    proyectos = data.get("proyectos") if isinstance(data.get("proyectos"), dict) else {}
    return {"proyectos": proyectos, "version": doc["version"] if doc else 0}


def override(store: Store, scope: str | None) -> dict[str, Any]:
    """El override del store de `scope` (campos válidos); vacío si no hay."""
    if not scope:
        return {}
    return _validos(leer(store)["proyectos"].get(scope))


def efectivo(cfg: Config, store: Store | None, scope: str | None) -> GitPermisos:
    base = cfg.git_de(scope)
    sobre = override(store, scope) if store is not None else {}
    return base.model_copy(update=sobre) if sobre else base


def guardar(
    store: Store,
    scope: str,
    cambios: Mapping[str, Any],
    if_version: int,
    by: str = "yo",
    cfg: Config | None = None,
) -> Doc:
    """Cambia el override de `scope` (`{campo: valor}`; `None` quita el campo y hereda). Con `cfg`,
    comprueba además que el resultado sea coherente (fusionar necesita PR). ValueError si algo no
    vale; VersionConflict si otro escribió antes."""
    if not isinstance(scope, str) or not _SCOPE_OK.match(scope):
        raise ValueError(i18n.t("proyecto no válido: {0}").format(repr(scope)))
    if not isinstance(cambios, Mapping) or not cambios:
        raise ValueError(i18n.t("faltan los cambios"))
    for k in cambios:
        if k not in CAMPOS:
            raise ValueError(f"cambio desconocido: {k!r} (valen {list(CAMPOS)})")
    doc = _doc(store)
    actual = doc["version"] if doc else 0
    if if_version != actual:
        raise VersionConflict(COLECCION, DOC_ID, actual)
    previo = leer(store)["proyectos"]
    nuevo = {k: v for k, v in {**override(store, scope), **cambios}.items() if v is not None}
    for k, v in nuevo.items():
        if k != "remote" and not isinstance(v, bool):
            raise ValueError(i18n.t("{0} debe ser verdadero o falso").format(k))
    try:
        parcial = GitPermisosParcial(**nuevo)
    except ValueError:  # solo puede ser el remoto; el error de pydantic no se enseña
        raise ValueError(
            i18n.t("el remoto es el nombre de un remoto de git (como «origin»), no una dirección")
        ) from None
    nuevo = parcial.model_dump(exclude_none=True)
    if cfg is not None:
        ef = cfg.git_de(scope).model_copy(update=nuevo)
        if ef.merge and not ef.pr:
            raise ValueError(
                i18n.t("fusionar necesita poder abrir PRs: desactiva también la fusión")
            )
    proyectos = {k: v for k, v in previo.items() if k != scope}
    if nuevo:
        proyectos[scope] = nuevo
    data = {
        "proyectos": proyectos,
        "lastAction": {
            "by": by,
            "summary": i18n.t("GitHub de {0} cambiado en Ajustes del proyecto").format(scope),
        },
    }
    return store.set(COLECCION, DOC_ID, data, doc["version"] if doc else None)
