"""Cancelar una tarea, y deshacerlo.

`cancelled` cuenta como cerrada pero NO es `done`, así que no desbloquea por sí sola a las tareas
que dependen de ella (`blockedBy` solo se resuelve con `done`). Quien cancela elige qué hacer con
las dependientes abiertas:

- `mantener`: no se tocan; siguen bloqueadas por una cancelada. Se apuntan en
  `cancelada.dependientes.ids`: la persona lo eligió.
- `quitar`: se les quita este bloqueo; las que no tengan otro bloqueo abierto pasan de `pending` a
  `frontier`.
- `cancelar`: se cancelan también, en cascada: las directas y las que cuelgan de ellas (la
  confirmación dice el total).

La marca `cancelada {at, by, motivo, antes, dependientes {accion, ids, liberadas}, por?}` guarda el
histórico y lo necesario para deshacer. Cancelar una tarea en marcha para su run como pausar
(`bandeja.pausas`): solo los de las conversaciones de esa tarea. No toca git: la rama y el trabajo
se quedan. Cada escritura lleva `lastAction` y su entrada en `timeline`.

Lo propio de cada instalación (un turno que soltar con la tarea) entra por `Reglas`, y cómo llamar
a la persona, por `nombre`.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from bandeja import i18n, pausas
from bandeja.linea import anadir, entrada, iso
from bandeja.store import DELETE, Doc, Store, VersionConflict
from bandeja.tareas import estado

log = logging.getLogger(__name__)

POR = "yo"  # la persona
ACCIONES = ("mantener", "quitar", "cancelar")
CERRADAS = ("done", "cancelled")
MOTIVO_MAX = 500
REINTENTOS = 3


def _sin_mas(store: Store, tid: str, cambios: dict[str, Any], version: int, at: str) -> None:
    store.update("tasks", tid, cambios, version)


@dataclass(frozen=True)
class Reglas:
    """Lo propio de cada instalación (`Extension.al_cancelar`)."""

    # Cómo se escribe la tarea que se cierra (p. ej. soltando en la misma transacción un turno)
    soltar: Callable[[Store, str, dict[str, Any], int, str], None] = _sin_mas


REGLAS = Reglas()


def abierta(t: dict[str, Any]) -> bool:
    return estado(t) not in CERRADAS


def _bloqueos(t: dict[str, Any]) -> list[str]:
    raw = t.get("blockedBy")
    return [x for x in raw if isinstance(x, str)] if isinstance(raw, list) else []


def dependientes_directas(store: Store, tid: str) -> list[str]:
    """Las tareas abiertas que nombran a `tid` en su `blockedBy`, en orden estable."""
    return sorted(
        d["id"]
        for d in store.list("tasks")
        if d["id"] != tid and tid in _bloqueos(d["data"]) and abierta(d["data"])
    )


def _cascada(store: Store, tid: str) -> list[str]:
    """Las dependientes abiertas, directas o indirectas, de `tid` (sin `tid`)."""
    todas = {d["id"]: d["data"] for d in store.list("tasks")}
    vistas: list[str] = []
    pila = [tid]
    while pila:
        actual = pila.pop()
        for i, t in sorted(todas.items()):
            if i != tid and i not in vistas and actual in _bloqueos(t) and abierta(t):
                vistas.append(i)
                pila.append(i)
    return vistas


def _firmado(texto: str, por: str, nombre: str | None) -> str:
    """«{texto} por Ana». La persona sin nombre dado (`nombre`) no se nombra."""
    quien = nombre if por == POR else por
    return i18n.t("{0} por {1}").format(texto, quien) if quien else texto


def _timeline(
    t: dict[str, Any], at: str, nuevo: str, por: str = POR
) -> list[dict[str, Any]] | None:
    try:
        return anadir(t.get("timeline"), entrada(at, nuevo, por))
    except (KeyError, TypeError, ValueError):
        log.exception("timeline ilegible")
        return None


def _dic(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else {}


def _limpiar_motivo(motivo: Any) -> str:
    if motivo is None:
        return ""
    if not isinstance(motivo, str):
        raise ValueError(i18n.t("motivo: texto"))
    return " ".join(motivo.split())[:MOTIVO_MAX]


def escribir(
    store: Store, tid: str, hacer: Any, at: str, *, soltar: Reglas | None = None
) -> Doc | None:
    """Relee la tarea y aplica `hacer(data) -> cambios | None`; reintenta ante un conflicto."""
    for _ in range(REINTENTOS):
        doc = store.get("tasks", tid)
        if doc is None:
            return None
        cambios = hacer(doc["data"])
        if cambios is None:
            return doc
        try:
            if soltar is not None:  # la tarea se cierra
                soltar.soltar(store, tid, cambios, doc["version"], at)
                return store.get("tasks", tid)
            return store.update("tasks", tid, cambios, doc["version"])
        except VersionConflict:
            continue
    raise VersionConflict("tasks", tid, None)


def marcar_cancelada(
    t: dict[str, Any],
    at: str,
    motivo: str,
    resumen: str,
    extra: dict[str, Any],
    por: str = POR,
) -> dict[str, Any]:
    antes = estado(t)
    cancelada: dict[str, Any] = {
        "at": at,
        "by": por,
        "motivo": motivo,
        "antes": "frontier" if antes == "running" else antes,
        **extra,
    }
    cambios: dict[str, Any] = {
        "status": "cancelled",
        "cancelada": cancelada,
        "lane": {DELETE: True},
        "updatedAt": at,
        "lastAction": {"at": at, "by": por, "summary": resumen},
    }
    tl = _timeline(t, at, "cancelled", por)
    if tl is not None:
        cambios["timeline"] = tl
    return cambios


async def cancelar(
    store: Store,
    runner: Any,
    tid: str,
    ahora: datetime,
    *,
    if_version: int,
    motivo: Any = None,
    dependientes: str = "mantener",
    parar_scope: Any = None,
    por: str = POR,
    nombre: str | None = None,
    reglas: Reglas = REGLAS,
) -> dict[str, Any]:
    """Cancela `tid` en nombre de `por` (la persona u otro que firme: un rol de la instalación).

    `KeyError` si no existe; `ValueError` si ya está cerrada o los datos no
    valen; `VersionConflict` si la tarea cambió desde que se leyó."""
    if dependientes not in ACCIONES:
        raise ValueError(f"dependientes: {', '.join(ACCIONES)}")
    texto = _limpiar_motivo(motivo)
    doc = store.get("tasks", tid)
    if doc is None:
        raise KeyError(tid)
    if doc["version"] != if_version:
        raise VersionConflict("tasks", tid, doc["version"])
    if not abierta(doc["data"]):
        raise ValueError(i18n.t("{0} ya está cerrada ({1})").format(tid, estado(doc["data"])))
    directas = dependientes_directas(store, tid)
    en_cascada = _cascada(store, tid) if dependientes == "cancelar" else []
    pausa = store.get(pausas.COLECCION, tid)
    sin_parar: list[str] = []  # runs cuyos procesos en segundo plano no se pudieron cerrar
    parados = await pausas.parar_runs(store, runner, tid, parar_scope, sin_parar=sin_parar)
    for otra in en_cascada:
        parados += await pausas.parar_runs(store, runner, otra, parar_scope, sin_parar=sin_parar)
    at = iso(ahora)
    resumen = _firmado(i18n.t("Cancelada"), por, nombre) + (f": {texto}" if texto else "")
    afectadas: list[str] = []
    liberadas: list[str] = []

    if dependientes == "quitar":
        for i in directas:
            if _quitar_bloqueo(store, i, tid, at, liberadas, por):
                afectadas.append(i)
    elif dependientes == "cancelar":
        afectadas = list(en_cascada)
    else:  # `mantener`: la persona eligió dejarlas así; se apuntan igual
        afectadas = list(directas)

    extra: dict[str, Any] = {
        "dependientes": {"accion": dependientes, "ids": afectadas, "liberadas": liberadas}
    }
    if pausa is not None:  # estaba en pausa: deshacer la devuelve a la pausa
        extra["pausa"] = pausa["data"]

    def cerrar(t: dict[str, Any]) -> dict[str, Any] | None:
        if not abierta(t):  # se cerró mientras se paraba el run: no se pisa
            raise VersionConflict("tasks", tid, None)  # se cerró mientras se paraba su run: 409
        return marcar_cancelada(t, at, texto, resumen, extra, por)

    try:
        nueva = escribir(store, tid, cerrar, at, soltar=reglas)
    except Exception:
        if dependientes == "quitar":  # lo de las dependientes se deshace: no queda a medias
            for i in afectadas:
                _poner_bloqueo(store, i, tid, at, i in liberadas, por)
        raise
    _borrar_pausa(store, tid)
    con_tid = i18n.t("Cancelada con {0}").format(tid)
    for i in afectadas if dependientes == "cancelar" else []:
        hija = store.get(pausas.COLECCION, i)
        extra_i: dict[str, Any] = {"por": tid, **({"pausa": hija["data"]} if hija else {})}
        escribir(
            store,
            i,
            lambda t, extra_i=extra_i: (
                marcar_cancelada(
                    t,
                    at,
                    con_tid,
                    _firmado(con_tid, por, nombre),
                    extra_i,
                    por,
                )
                if abierta(t)
                else None
            ),
            at,
            soltar=reglas,
        )
        _borrar_pausa(store, i)
    return {
        "cancelada": tid,
        "version": nueva["version"] if nueva else None,
        "dependientes": {"accion": dependientes, "ids": afectadas, "liberadas": liberadas},
        "parados": parados,
        **({"sinParar": len(sin_parar)} if sin_parar else {}),
    }


def _devolver_pausa(store: Store, tid: str, pausa: dict[str, Any] | None) -> None:
    """Si estaba en pausa al cancelarla, deshacer la devuelve a la pausa."""
    if pausa and store.get(pausas.COLECCION, tid) is None:
        with contextlib.suppress(VersionConflict):
            store.set(pausas.COLECCION, tid, pausa, None)


def _borrar_pausa(store: Store, tid: str) -> None:
    previa = store.get(pausas.COLECCION, tid)
    if previa is not None:
        with contextlib.suppress(VersionConflict):
            store.delete(pausas.COLECCION, tid, previa["version"])


def _quitar_bloqueo(
    store: Store, i: str, tid: str, at: str, liberadas: list[str], por: str = POR
) -> bool:
    """Quita `tid` del `blockedBy` de `i`; si no le quedan bloqueos abiertos y estaba `pending`,
    pasa a `frontier`. Devuelve si cambió algo."""
    todas = {d["id"]: d["data"] for d in store.list("tasks")}
    cambio = [False]

    def hacer(t: dict[str, Any]) -> dict[str, Any] | None:
        restantes = [b for b in _bloqueos(t) if b != tid]
        if len(restantes) == len(_bloqueos(t)):
            return None
        cambio[0] = True
        cambios: dict[str, Any] = {
            "blockedBy": restantes,
            "updatedAt": at,
            "lastAction": {
                "at": at,
                "by": por,
                "summary": i18n.t("Bloqueo de {0} quitado: {0} se canceló").format(tid),
            },
        }
        abiertos = [b for b in restantes if b in todas and estado(todas[b]) != "done"]
        if estado(t) == "pending" and not abiertos:
            cambios["status"] = "frontier"
            tl = _timeline(t, at, "frontier", por)
            if tl is not None:
                cambios["timeline"] = tl
            if i not in liberadas:
                liberadas.append(i)
        return cambios

    escribir(store, i, hacer, at)
    return cambio[0]


def _reabrir_una(store: Store, tid: str, at: str, resumen: str, por: str = POR) -> Doc | None:
    def hacer(t: dict[str, Any]) -> dict[str, Any] | None:
        if estado(t) != "cancelled":
            return None
        c = _dic(t.get("cancelada"))
        previo = c.get("antes")
        antes = (
            previo
            if previo in ("pending", "frontier", "blocked-question", "failed")
            else "frontier"
        )
        cambios: dict[str, Any] = {
            "status": antes,
            "cancelada": {DELETE: True},
            "updatedAt": at,
            "lastAction": {"at": at, "by": por, "summary": resumen},
        }
        tl = _timeline(t, at, antes, por)
        if tl is not None:
            cambios["timeline"] = tl
        return cambios

    return escribir(store, tid, hacer, at)


def reabrir(
    store: Store, tid: str, ahora: datetime, por: str = POR, *, nombre: str | None = None
) -> dict[str, Any]:
    """Deshace la cancelación de `tid`: vuelve a su estado de antes (una en marcha, a `frontier`),
    devuelve el bloqueo a las dependientes a las que se les quitó y reabre las canceladas con ella.
    `KeyError` si no existe; `ValueError` si no está cancelada."""
    doc = store.get("tasks", tid)
    if doc is None:
        raise KeyError(tid)
    if estado(doc["data"]) != "cancelled":
        raise ValueError(i18n.t("{0} no está cancelada").format(tid))
    cancelada = _dic(doc["data"].get("cancelada"))
    dep = _dic(cancelada.get("dependientes"))
    c_pausa = _dic(cancelada.get("pausa")) or None
    ids = [x for x in dep.get("ids") or [] if isinstance(x, str)]
    liberadas = [x for x in dep.get("liberadas") or [] if isinstance(x, str)]
    at = iso(ahora)
    _reabrir_una(store, tid, at, _firmado(i18n.t("Cancelación deshecha"), por, nombre), por)
    _devolver_pausa(store, tid, c_pausa)
    reabiertas: list[str] = []
    for i in ids:
        if dep.get("accion") == "quitar":
            _poner_bloqueo(store, i, tid, at, i in liberadas, por)
            reabiertas.append(i)
        elif dep.get("accion") == "cancelar":
            hijo = store.get("tasks", i)
            con = _dic(hijo["data"].get("cancelada")).get("por") if hijo else None
            if hijo and estado(hijo["data"]) == "cancelled" and con == tid:
                pausa_i = _dic(_dic(hijo["data"].get("cancelada")).get("pausa")) or None
                _reabrir_una(store, i, at, i18n.t("Cancelación deshecha con {0}").format(tid), por)
                _devolver_pausa(store, i, pausa_i)
                reabiertas.append(i)
    return {"reabierta": tid, "dependientes": reabiertas}


def _poner_bloqueo(
    store: Store, i: str, tid: str, at: str, vuelve_a_pending: bool, por: str = POR
) -> None:
    def hacer(t: dict[str, Any]) -> dict[str, Any] | None:
        bloqueos = _bloqueos(t)
        if tid in bloqueos or not abierta(t):
            return None
        cambios: dict[str, Any] = {
            "blockedBy": [*bloqueos, tid],
            "updatedAt": at,
            "lastAction": {
                "at": at,
                "by": por,
                "summary": i18n.t("Bloqueo de {0} devuelto: se reabrió").format(tid),
            },
        }
        if vuelve_a_pending and estado(t) == "frontier":
            cambios["status"] = "pending"
            tl = _timeline(t, at, "pending", por)
            if tl is not None:
                cambios["timeline"] = tl
        return cambios

    escribir(store, i, hacer, at)
