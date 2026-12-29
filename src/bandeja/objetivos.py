"""Objetivos por proyecto: un árbol (destino, mes, semana y día) del que cuelgan las tareas.

Son los documentos de la colección `goals` que la vista de cada proyecto ya usa para agrupar
(`task.goal`). Aquí está lo que la persona hace desde la app: añadir, renombrar, cerrar y colgar.
El modelo está en `objetivos_modelo.py` y las reglas de quién cambia qué, en `objetivos_cambiar.py`.
"""

from __future__ import annotations

import secrets
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from bandeja import i18n
from bandeja import objetivos_cambiar as reglas
from bandeja import objetivos_modelo as modelo
from bandeja.store import DELETE, Doc, Store, VersionConflict

COLECCION = "goals"
HORIZONTES = modelo.HORIZONTES
ESTADOS = ("activo", "logrado", "abandonado")  # los que la persona pone desde el árbol
ORIGEN = "persona"
ORIGENES = modelo.ORIGENES
TITULO_MAX = 120
ABIERTAS = ("frontier", "pending", "running", "blocked-question")


def _titulo(valor: Any) -> str:
    titulo = " ".join(str(valor or "").split())
    if not titulo or len(titulo) > TITULO_MAX:
        raise ValueError(
            i18n.t("el objetivo necesita un título de hasta {0} caracteres").format(TITULO_MAX)
        )
    return titulo


def _mas_largo(padre: Mapping[str, Any], hijo: str) -> bool:
    return HORIZONTES.index(modelo.horizonte(dict(padre))) < HORIZONTES.index(hijo)


def _escribir(store: Store, gid: str, cambios: dict[str, Any], version: int | None) -> None:
    reglas.cambiar(
        store,
        gid,
        cambios,
        by=reglas.PERSONA,
        motivo=i18n.t("Desde la app"),
        origen=ORIGEN,
        ahora=datetime.now(UTC),
        if_version=version,
        origenes=ORIGENES,
    )


def arbol(store: Store, scope: str) -> dict[str, Any]:
    """Los objetivos vivos y logrados de un proyecto con sus tareas, y las abiertas sin objetivo."""
    goals = {
        d["id"]: (d["data"], d["version"])
        for d in store.list(COLECCION)
        if d["data"].get("scope") == scope
        and modelo.es_objetivo(d["data"])
        and modelo.estado(d["data"]) in ("activo", "logrado")
    }
    tareas = [
        {
            "id": d["id"],
            "title": str(d["data"].get("title") or d["id"]),
            "status": str(d["data"].get("status") or ""),
            "goal": d["data"].get("goal") if isinstance(d["data"].get("goal"), str) else None,
        }
        for d in store.list("tasks")
        if d["data"].get("scope") == scope and d["data"].get("status") != "cancelled"
    ]
    fichas: dict[str, dict[str, Any]] = {}
    for gid, (g, version) in goals.items():
        padre = g.get("parent")
        horizonte = modelo.horizonte(g)
        # Lo escribe también Claude: lo que no sea el id de uno más largo de aquí se ignora.
        cuelga = (
            isinstance(padre, str) and padre in goals and _mas_largo(goals[padre][0], horizonte)
        )
        fichas[gid] = {
            "id": gid,
            "title": str(g.get("title") or gid),
            "horizon": horizonte,
            "status": modelo.estado(g),
            "order": modelo.orden(g),
            "parent": padre if cuelga else None,
            "version": version,
            "tareas": sorted(
                (t for t in tareas if t["goal"] == gid),
                key=lambda t: (t["status"] == "done", t["id"]),
            ),
        }
    orden = sorted(
        fichas.values(),
        key=lambda f: (
            f["status"] != "activo",
            HORIZONTES.index(f["horizon"]),
            f["order"],
            f["id"],
        ),
    )

    def con_hijos(f: dict[str, Any]) -> list[dict[str, Any]]:
        # Los padres siempre son de un horizonte más largo: no puede haber ciclos.
        propias: list[dict[str, Any]] = f["tareas"]
        return propias + [t for h in orden if h["parent"] == f["id"] for t in con_hijos(h)]

    for f in orden:
        suyas = con_hijos(f)
        f["total"] = len(suyas)
        f["hechas"] = sum(t["status"] == "done" for t in suyas)
    return {
        "objetivos": orden,
        "sinObjetivo": [t for t in tareas if t["status"] in ABIERTAS and t["goal"] not in goals],
    }


def _del_proyecto(store: Store, gid: Any, scope: str) -> Doc:
    doc = store.get(COLECCION, gid) if isinstance(gid, str) and gid else None
    if doc is None or doc["data"].get("scope") != scope or not modelo.es_objetivo(doc["data"]):
        raise ValueError(i18n.t("ese objetivo no es de este proyecto"))
    return doc


def crear(
    store: Store, scope: str, titulo: Any, horizonte: Any, padre: Any = None, due: Any = None
) -> str:
    if horizonte not in HORIZONTES:
        raise ValueError(i18n.t("el horizonte es «destino», «mes», «semana» o «dia»"))
    data: dict[str, Any] = {
        "scope": scope,
        "title": _titulo(titulo),
        "type": "goal",
        "horizon": horizonte,
        "status": "activo",
        "order": sum(1 for d in store.list(COLECCION) if d["data"].get("scope") == scope) + 1,
    }
    if padre:
        p = _del_proyecto(store, padre, scope)
        if not _mas_largo(p["data"], horizonte):
            raise ValueError(i18n.t("un objetivo solo cuelga de otro más largo"))
        data["parent"] = padre
    if due:
        data["due"] = due  # `objetivos_cambiar` comprueba que sea una fecha que existe
    gid = f"obj-{secrets.token_hex(4)}"
    _escribir(store, gid, data, None)
    return gid


def cambiar(store: Store, gid: str, cambios: Mapping[str, Any], version: int) -> None:
    """Título, fecha (`due`; vacía la quita) o estado (logrado, abandonado o activo)."""
    doc = store.get(COLECCION, gid)
    if doc is None or not modelo.es_objetivo(doc["data"]):
        raise KeyError(gid)
    patch: dict[str, Any] = {}
    if "title" in cambios:
        patch["title"] = _titulo(cambios["title"])
    if "due" in cambios:
        patch["due"] = cambios["due"] or None
    if "status" in cambios:
        if cambios["status"] not in ESTADOS:
            raise ValueError(i18n.t("el estado es uno de: {0}").format(", ".join(ESTADOS)))
        patch["status"] = cambios["status"]
        # La vista de cada proyecto no mira `status`: `oculto` es lo que la hace dejar de salir.
        patch["oculto"] = True if cambios["status"] == "abandonado" else None
    if not patch:
        raise ValueError(i18n.t("no hay nada que cambiar"))
    _escribir(store, gid, patch, version)


def colgar(store: Store, tid: str, gid: Any) -> None:
    """Cuelga una tarea de un objetivo de su proyecto, o la suelta (`None`). No toca `updatedAt`:
    ordenar no es trabajar en ella."""
    for _ in range(5):
        doc = store.get("tasks", tid)
        if doc is None:
            raise KeyError(tid)
        if gid is not None:
            _del_proyecto(store, gid, str(doc["data"].get("scope") or ""))
        at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        patch = {
            "goal": gid if gid is not None else {DELETE: True},
            "lastAction": {
                "at": at,
                "by": "yo",
                "summary": i18n.t("Objetivo cambiado desde la bandeja"),
            },
        }
        try:
            store.update("tasks", tid, patch, doc["version"])
            return
        except VersionConflict:
            continue
    raise VersionConflict("tasks", tid, None)
