"""Quién lleva cada conversación, guardado en el núcleo.

- `auto`: la arrancó el sistema (tareas programadas, extensiones), no el usuario. La lista del
  chat las esconde por defecto y no avisa de ellas: el usuario no tiene el control.
- `usuarioAt`: la última vez que el usuario escribió en ella. Una automática en la que escribe
  pasa a ser suya: vuelve a la lista y avisa como las demás.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from bandeja import i18n
from bandeja.esperas import ids_pendientes, pendiente_sin
from bandeja.store import Doc, Store, VersionConflict

log = logging.getLogger(__name__)

# Lo que muestra el chat como primer mensaje de las automáticas de antes.
DISPLAYS_AUTO = (
    "Ronda de triaje",
    "Reportes del día",
    "Revisión · {tid}",
    "Lanzada por el orquestador",
)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def _actualizar(store: Store, sid: str, cambios: dict[str, Any]) -> Doc:
    for _ in range(5):  # el runner también escribe la sesión: se reintenta
        doc = store.get("sessions", sid)
        if doc is None:
            raise KeyError(sid)
        try:
            return store.update("sessions", sid, cambios, doc["version"])
        except VersionConflict:
            continue
    raise VersionConflict("sessions", sid, None)


def marcar_auto(store: Store, sid: str) -> None:
    """La sesión la arrancó el sistema. Es un aviso: si falla, el run sale igual."""
    try:
        _actualizar(store, sid, {"auto": True})
    except Exception:
        log.exception(i18n.t("no se pudo marcar como automática la sesión %s"), sid)


def cerrar_pregunta(store: Store, sid: str, tool: str) -> None:
    """El usuario aparta el aviso `tool` sin escribir en la conversación: si es la pregunta que la
    sesión espera, deja de esperarla. El run ya acabó, así que nada más la cierra (el runner lo
    hace solo al contestar; aquí no hay mensaje)."""
    doc = store.get("sessions", sid)
    if doc is None:
        return
    pend = doc["data"].get("preguntaPendiente")
    if tool not in ids_pendientes(pend):
        return
    nueva = pendiente_sin(pend, [tool])  # Las otras cartas de la conversación siguen
    try:
        if nueva is not None:
            _actualizar(store, sid, {"preguntaPendiente": nueva})
        else:
            _actualizar(store, sid, {"preguntaPendiente": {"__delete__": True}})
    except VersionConflict:
        log.warning(i18n.t("no se pudo cerrar la pregunta pendiente de la sesión %s"), sid)


def del_usuario(store: Store, sid: str, ahora: datetime) -> None:
    """El usuario escribió en la sesión: pasa a ser suya y, si estaba oculta, vuelve a la lista
    Va después de lanzar el run: si falla, el mensaje ya va."""
    doc = store.get("sessions", sid)
    if doc is None:
        return
    cambios: dict[str, Any] = {"usuarioAt": _iso(ahora)}
    if doc["data"].get("hiddenAt"):
        cambios["hiddenAt"] = {"__delete__": True}
    try:
        _actualizar(store, sid, cambios)
    except VersionConflict:
        log.warning(i18n.t("no se pudo apuntar el mensaje del usuario en la sesión %s"), sid)


def _era_auto(d: dict[str, Any], primero: dict[str, Any] | None) -> bool:
    if d.get("orquestador"):
        return False  # la del orquestador es la conversación fija del usuario
    if d.get("launcher") or d.get("review"):
        return True
    display = str((primero or {}).get("display") or "")
    return display.startswith(tuple(p for d in DISPLAYS_AUTO for p in i18n.prefijos(d)))


def migrar(store: Store) -> int:
    """Una vez, al arrancar: las sesiones de antes toman `auto` y `usuarioAt` (si el
    usuario escribió en una automática: todo run después del primero es suyo).
    Devuelve cuántas se migraron."""
    faltan = [d for d in store.list("sessions") if "auto" not in d["data"]]
    if not faltan:
        return 0
    runs: dict[str, list[dict[str, Any]]] = {}
    for r in store.list("runs", sin=("steps",)):
        runs.setdefault(str(r["data"].get("session") or ""), []).append(r["data"])
    for d in faltan:
        suyos = sorted(runs.get(d["id"], []), key=lambda r: str(r.get("createdAt") or ""))
        auto = _era_auto(d["data"], suyos[0] if suyos else None)
        cambios: dict[str, Any] = {"auto": auto}
        if auto and len(suyos) > 1:
            cambios["usuarioAt"] = str(suyos[-1].get("createdAt") or "") or None
        _actualizar(store, d["id"], {k: v for k, v in cambios.items() if v is not None})
    return len(faltan)
