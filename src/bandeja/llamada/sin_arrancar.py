"""El aviso «Tu encargo no llegó a empezar»: los encargos por voz que un arranque dejó libres
(`encargo.soltar_sin_agente`) y que nadie ha tocado desde entonces, y lo que la persona puede
hacer con ellos (lanzarlos o descartar el aviso).

No guarda nada propio: se lee de la tarea. En cuanto alguien la escribe (se lanza, se cancela, se
aparta o se descarta el aviso) deja de estar pendiente, así que no reaparece en otro arranque."""

from __future__ import annotations

import contextlib
from datetime import datetime
from typing import Any

from bandeja import bandeja, i18n, sesiones
from bandeja.linea import entrada, iso
from bandeja.store import Doc, Store, VersionConflict

_lanzando: set[str] = set()  # un doble toque llega mientras el primero aún arranca al agente


def _soltada_y_sin_tocar(doc: Doc) -> bool:
    """Se mira el tipo antes de usar cada campo: la tarea la puede haber escrito cualquiera."""
    t = doc["data"]
    etiquetas, ultima = t.get("labels"), t.get("lastAction")
    return (
        isinstance(etiquetas, list)
        and "Voz" in etiquetas
        and isinstance(ultima, dict)
        and ultima.get("by") == "reinicio"
        and not t.get("lane")
        and not t.get("later")
        and not t.get("snoozeUntil")
    )


def pendientes(store: Store) -> list[Doc]:
    """Las que esperan un sí, por orden de id. Una con algún run ya tiene quien la haga."""
    docs = {
        d["id"]: d
        for d in store.query("tasks", [("status", "==", "frontier")])
        if _soltada_y_sin_tocar(d)
    }
    if not docs:
        return []
    suyas = {
        s["id"]: str(s["data"]["task"])
        for s in store.query("sessions", [("task", "in", list(docs))])
    }
    for r in store.query("runs", [("session", "in", list(suyas))], sin=("steps",)):
        docs.pop(suyas[str(r["data"]["session"])], None)
    return [docs[tid] for tid in sorted(docs)]


def para_web(store: Store) -> list[dict[str, str]]:
    return [
        {"id": d["id"], "titulo": str(d["data"].get("title") or d["id"])} for d in pendientes(store)
    ]


def _pendiente(store: Store, tid: str) -> Doc | None:
    return next((d for d in pendientes(store) if d["id"] == tid), None)


async def lanzar(
    store: Store,
    runner: Any,
    tid: str,
    *,
    owner_de: Any,
    nota: str,
    ahora: datetime,
) -> str | None:
    """Arranca el agente del encargo y devuelve su run; None si ya no está pendiente (otro toque,
    otra pestaña), así que nunca se lanzan dos. La tarea se escribe después del run: un corte
    entre medias deja un run guardado, que `recover` vuelve a encolar."""
    if tid in _lanzando or (suyo := _pendiente(store, tid)) is None:
        return None
    dictado = suyo["data"].get("dictado")
    if not isinstance(dictado, str) or not dictado.strip():
        dictado = i18n.t("Haz este encargo.")  # un encargo de antes de que se guardara
    _lanzando.add(tid)
    try:
        sid, rid = await bandeja.hablar(store, runner, tid, dictado, owner_de=owner_de, nota=nota)
    finally:
        _lanzando.discard(tid)
    sesiones.del_usuario(store, sid, ahora)
    doc = store.get("tasks", tid)
    if doc is not None and doc["data"].get("status") == "frontier":
        t, at = doc["data"], iso(ahora)
        # Si alguien la escribe justo ahora, manda lo suyo: el agente ya está en marcha.
        with contextlib.suppress(VersionConflict):
            store.update(
                "tasks",
                tid,
                {
                    "status": "running",
                    "updatedAt": at,
                    "startedAt": at,
                    "timeline": [*(t.get("timeline") or []), entrada(at, "running", "yo")],
                    "lastAction": {
                        "at": at,
                        "by": "yo",
                        "summary": i18n.t("Lanzado desde el aviso"),
                    },
                },
                doc["version"],
            )
    return rid


def descartar(store: Store, tid: str, ahora: datetime) -> None:
    """Quita el aviso sin lanzar nada: la tarea sigue libre en el tablero."""
    doc = _pendiente(store, tid)
    if doc is None:
        return
    at = iso(ahora)
    with contextlib.suppress(VersionConflict):
        store.update(
            "tasks",
            tid,
            {
                "updatedAt": at,
                "lastAction": {"at": at, "by": "yo", "summary": i18n.t("Aviso descartado")},
            },
            doc["version"],
        )
