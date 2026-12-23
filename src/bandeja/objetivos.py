"""Objetivos por proyecto: un árbol de mes y semana del que cuelgan las tareas.

Son los documentos de la colección `goals` que la vista de cada proyecto ya usa para agrupar
(`task.goal`); aquí solo se les añade `horizon` (mes o semana), `parent` y `status`. Uno sin
`horizon` se lee como mes y uno sin `status`, como activo."""

from __future__ import annotations

import secrets
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from bandeja.store import DELETE, Doc, Store, VersionConflict

COLECCION = "goals"
HORIZONTES = ("mes", "semana")
ESTADOS = ("activo", "logrado", "abandonado")
TITULO_MAX = 120
ABIERTAS = ("frontier", "pending", "running", "blocked-question")


def _es_objetivo(g: Mapping[str, Any]) -> bool:
    return bool(g.get("type", "goal") == "goal")


def _horizonte(g: Mapping[str, Any]) -> str:
    return "semana" if g.get("horizon") == "semana" else "mes"


def _titulo(valor: Any) -> str:
    titulo = " ".join(str(valor or "").split())
    if not titulo or len(titulo) > TITULO_MAX:
        raise ValueError(f"el objetivo necesita un título de hasta {TITULO_MAX} caracteres")
    return titulo


def arbol(store: Store, scope: str) -> dict[str, Any]:
    """Los objetivos vivos y logrados de un proyecto con sus tareas, y las abiertas sin objetivo."""
    goals = {
        d["id"]: (d["data"], d["version"])
        for d in store.list(COLECCION)
        if d["data"].get("scope") == scope
        and _es_objetivo(d["data"])
        and d["data"].get("status", "activo") in ("activo", "logrado")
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
        # Lo escribe también Claude: lo que no sea el id de un mes de aquí se ignora.
        cuelga = (
            isinstance(padre, str)
            and padre in goals
            and _horizonte(goals[padre][0]) == "mes"
            and _horizonte(g) == "semana"
        )
        fichas[gid] = {
            "id": gid,
            "title": str(g.get("title") or gid),
            "horizon": _horizonte(g),
            "status": g.get("status", "activo"),
            "order": g.get("order") if isinstance(g.get("order"), int) else 99,
            "parent": padre if cuelga else None,
            "version": version,
            "tareas": sorted(
                (t for t in tareas if t["goal"] == gid),
                key=lambda t: (t["status"] == "done", t["id"]),
            ),
        }
    orden = sorted(fichas.values(), key=lambda f: (f["status"] != "activo", f["order"], f["id"]))
    for f in orden:
        suyas = f["tareas"] + [t for h in orden if h["parent"] == f["id"] for t in h["tareas"]]
        f["total"] = len(suyas)
        f["hechas"] = sum(t["status"] == "done" for t in suyas)
    return {
        "objetivos": orden,
        "sinObjetivo": [t for t in tareas if t["status"] in ABIERTAS and t["goal"] not in goals],
    }


def _del_proyecto(store: Store, gid: Any, scope: str) -> Doc:
    doc = store.get(COLECCION, gid) if isinstance(gid, str) and gid else None
    if doc is None or doc["data"].get("scope") != scope or not _es_objetivo(doc["data"]):
        raise ValueError("ese objetivo no es de este proyecto")
    return doc


def crear(store: Store, scope: str, titulo: Any, horizonte: Any, padre: Any = None) -> str:
    if horizonte not in HORIZONTES:
        raise ValueError("el horizonte es «mes» o «semana»")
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
        if horizonte != "semana" or _horizonte(p["data"]) != "mes":
            raise ValueError("solo un objetivo de semana cuelga de uno de mes")
        data["parent"] = padre
    gid = f"obj-{secrets.token_hex(4)}"
    store.set(COLECCION, gid, data, None)
    return gid


def cambiar(store: Store, gid: str, cambios: Mapping[str, Any], version: int) -> None:
    """Título o estado (logrado, abandonado o de vuelta a activo)."""
    doc = store.get(COLECCION, gid)
    if doc is None or not _es_objetivo(doc["data"]):
        raise KeyError(gid)
    patch: dict[str, Any] = {}
    if "title" in cambios:
        patch["title"] = _titulo(cambios["title"])
    if "status" in cambios:
        if cambios["status"] not in ESTADOS:
            raise ValueError(f"el estado es uno de: {', '.join(ESTADOS)}")
        patch["status"] = cambios["status"]
        # La vista de cada proyecto no mira `status`: `oculto` es lo que la hace dejar de salir.
        patch["oculto"] = True if cambios["status"] == "abandonado" else {DELETE: True}
    if not patch:
        raise ValueError("no hay nada que cambiar")
    store.update(COLECCION, gid, patch, version)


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
            "lastAction": {"at": at, "by": "yo", "summary": "Objetivo cambiado desde la bandeja"},
        }
        try:
            store.update("tasks", tid, patch, doc["version"])
            return
        except VersionConflict:
            continue
    raise VersionConflict("tasks", tid, None)
