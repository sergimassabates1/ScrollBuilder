"""Quién lleva cada conversación y qué ha visto el usuario, guardado en el núcleo.

- `auto`: la arrancó el sistema (tareas programadas, extensiones), no el usuario. La lista del
  chat las esconde por defecto y no avisa de ellas: el usuario no tiene el control.
- `usuarioAt`: la última vez que el usuario escribió en ella. Una automática en la que escribe
  pasa a ser suya: vuelve a la lista y avisa como las demás.
- `seenAt`: `endedAt` del último run que el usuario vio. Va en el núcleo y no en cada dispositivo:
  lo leído en el PC está leído en el móvil.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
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
# Al migrar, lo que terminó hace más de esto se da por visto: lo reciente lo deciden los
# dispositivos al subir lo que cada uno tenía visto.
VISTO_SI_MAS_DE = timedelta(days=1)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def _instante(valor: Any) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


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


def marcar_vistas(store: Store, vistas: dict[str, Any], ahora: datetime) -> int:
    """Apunta lo visto (id de sesión → `endedAt` del último run visto). Solo avanza: lo que un
    dispositivo vio antes no deshace lo que otro vio después. Nunca pasa del final del último run
    (o de ahora): una fecha futura dejaría la conversación sin avisar para siempre. Se valida
    todo el lote antes de escribir. Devuelve cuántas cambiaron."""
    lote: list[tuple[str, str, datetime]] = []
    for sid, valor in vistas.items():
        cuando = _instante(valor) if isinstance(valor, str) else None
        if cuando is None:
            raise ValueError(i18n.t("fecha no válida para {0}: {1}").format(sid, repr(valor)))
        lote.append((sid, valor, cuando))
    n = 0
    for sid, valor, cuando in lote:
        doc = store.get("sessions", sid)
        if doc is None:
            continue  # borrada o de otro store: no es un error del cliente
        fin_txt = str((doc["data"].get("lastRun") or {}).get("endedAt") or "")
        fin = _instante(fin_txt) if fin_txt else None
        if fin is not None and cuando > fin:
            valor, cuando = fin_txt, fin
        elif fin is None and cuando > ahora:
            valor, cuando = _iso(ahora), ahora
        previo = _instante(doc["data"].get("seenAt") or "")
        if previo is not None and previo >= cuando:
            continue
        # Tal cual llega (es el `endedAt` del run): recortarlo lo dejaría por debajo y sin ver.
        _actualizar(store, sid, {"seenAt": valor})
        n += 1
    return n


def _era_auto(d: dict[str, Any], primero: dict[str, Any] | None) -> bool:
    if d.get("orquestador"):
        return False  # la del orquestador es la conversación fija del usuario
    if d.get("launcher") or d.get("review"):
        return True
    display = str((primero or {}).get("display") or "")
    return display.startswith(tuple(p for d in DISPLAYS_AUTO for p in i18n.prefijos(d)))


def migrar(store: Store, ahora: datetime) -> int:
    """Una vez, al arrancar: las sesiones de antes toman `auto`, `usuarioAt` (si el
    usuario escribió en una automática: todo run después del primero es suyo) y `seenAt` (lo
    terminado hace más de un día). Devuelve cuántas se migraron."""
    faltan = [d for d in store.list("sessions") if "auto" not in d["data"]]
    if not faltan:
        return 0
    runs: dict[str, list[dict[str, Any]]] = {}
    for r in store.list("runs", sin=("steps",)):
        runs.setdefault(str(r["data"].get("session") or ""), []).append(r["data"])
    limite = ahora - VISTO_SI_MAS_DE
    for d in faltan:
        suyos = sorted(runs.get(d["id"], []), key=lambda r: str(r.get("createdAt") or ""))
        auto = _era_auto(d["data"], suyos[0] if suyos else None)
        cambios: dict[str, Any] = {"auto": auto}
        if auto and len(suyos) > 1:
            cambios["usuarioAt"] = str(suyos[-1].get("createdAt") or "") or None
        ultimo = d["data"].get("lastRun") or {}
        fin = _instante(ultimo.get("endedAt") or "")
        if fin is not None and fin < limite and not d["data"].get("seenAt"):
            cambios["seenAt"] = ultimo["endedAt"]
        _actualizar(store, d["id"], {k: v for k, v in cambios.items() if v is not None})
    return len(faltan)
