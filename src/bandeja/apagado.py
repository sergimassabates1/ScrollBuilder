"""Interruptor general de las tareas automáticas: encendido, apagado suave y apagado total.

- **Encendido**: el lanzador arranca tareas nuevas. Si venía de un apagado total, reanuda lo que ese
  apagado dejó a medias (y solo eso: lo que la persona pausó a mano se queda pausado).
- **Apagado suave**: no se lanzan tareas nuevas y lo que corre termina solo. Es `bloqueos.todo`.
- **Apagado total**: apagado suave y además se para cualquier tarea automática, esté como esté: las
  que corren quedan a medias hasta que se encienda otra vez y las revisiones en marcha se cortan,
  sin gastar intento, y se relanzan al encender.

El modo se guarda en `config/apagado` (`{modo}`) porque «total» no se puede deducir (con nada en
marcha no deja ninguna pausa). Solo vale mientras `bloqueos.todo` siga cerrado: si alguien lo abre
por otra vía, el modo es «encendido». En apagado suave las revisiones siguen: cierran trabajo ya
hecho.

Lo propio de cada instalación (quién lo paró y cómo pausa sus tareas) entra por `Reglas`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from bandeja import bloqueos, ciclo, i18n, pausas, solo_carpeta
from bandeja.linea import iso
from bandeja.store import Store, VersionConflict

log = logging.getLogger(__name__)

COLECCION = "config"
DOC = "apagado"
# Las pausas de un apagado total se reconocen porque su motivo empieza así, lo pusiera quien fuera
MOTIVO = "apagado total"
MODOS = ("encendido", "suave", "total")


@dataclass(frozen=True)
class Reglas:
    motivo: str = MOTIVO  # el de sus pausas; tiene que empezar por `MOTIVO`
    pausa: pausas.Reglas = pausas.REGLAS


REGLAS = Reglas()


def modo(store: Store) -> str:
    """El modo que vale ahora."""
    if not bloqueos.leer(store).todo:
        return "encendido"
    doc = store.get(COLECCION, DOC)
    return "total" if doc and doc["data"].get("modo") == "total" else "suave"


def _guardar_modo(store: Store, nuevo: str, ahora: datetime, by: str) -> None:
    previo = store.get(COLECCION, DOC)
    datos = {
        "modo": nuevo,
        "at": iso(ahora),
        "by": by,
        "lastAction": {"at": iso(ahora), "by": by, "summary": f"apagado: {nuevo}"},
    }
    if previo is None:
        store.set(COLECCION, DOC, datos, None)
    else:
        store.update(COLECCION, DOC, datos, previo["version"])


def paradas(store: Store) -> list[tuple[str, str]]:
    """Las pausas que puso un apagado total, como (tarea, proyecto)."""
    return sorted(
        (str(d["id"]), str(d["data"].get("scope") or ""))
        for d in store.list(pausas.COLECCION)
        if str(d["data"].get("motivo") or "").startswith(MOTIVO)
    )


def _corriendo(store: Store) -> list[str]:
    """Tareas con un run vivo (en cola o corriendo) en sus sesiones de trabajo."""
    sesiones = ciclo.sesiones_de_trabajo(store)
    ultimos = ciclo.ultimos_runs(store, list(sesiones))
    ids: list[str] = []
    for sid, datos in sesiones.items():
        tarea = str(datos["task"])
        if (ultimos.get(sid) or {}).get("status") in ciclo.VIVOS and tarea not in ids:
            ids.append(tarea)
    return sorted(ids)


def marcar_cortada(store: Store, sid: str, marca: dict[str, Any]) -> None:
    """Relee y reintenta: el runner escribe en la sesión mientras corre."""
    for intento in range(5):
        doc = store.get("sessions", sid)
        if doc is None:
            return
        try:
            store.update("sessions", sid, {"cortada": marca}, doc["version"])
            return
        except VersionConflict:
            if intento == 4:
                raise


async def cortar_revisiones(
    store: Store,
    runner: Any,
    ahora: datetime,
    by: str,
    parar_scope: pausas.PararScope | None = None,
) -> tuple[list[str], list[str]]:
    """Para las sesiones de revisión vivas: (cortadas, las que no se pudo). Quedan
    marcadas con `cortada`: no cuentan como intento, así que al encender
    se lanza otra. Un fallo no deja sin parar a las demás."""
    sids = sorted(d["id"] for d in store.list("sessions") if d["data"].get("review"))
    ultimos = ciclo.ultimos_runs(store, sids)
    cortadas: list[str] = []
    sin_parar: list[str] = []
    for sid in sids:
        if (ultimos.get(sid) or {}).get("status") not in ciclo.VIVOS:
            continue
        try:
            # La marca va antes de parar: si el lanzador pasa entre medias, ya no la cuenta.
            marcar_cortada(store, sid, {"at": iso(ahora), "by": by})
            await pausas.parar_runs(store, runner, "", parar_scope, vivas=[sid])
            cortadas.append(sid)
        except Exception:
            log.exception("%s: no se pudo cortar", sid)
            sin_parar.append(sid)
    return cortadas, sin_parar


async def _reanudar_las_del_apagado(
    store: Store, runner: Any, ahora: datetime, hecho: dict[str, Any], reglas: Reglas
) -> None:
    """Reanuda las pausadas por un apagado total (no las pausadas a mano), una a una:
    si una falla se apunta en `fallidas` y se sigue con las demás. Con «Solo la carpeta del
    proyecto» no se reanuda ninguna (sin terminal fallarían): siguen en pausa."""
    if (cfg := getattr(runner, "cfg", None)) is not None and solo_carpeta.activo(cfg):
        return
    for tid, _ in paradas(store):
        try:
            r = await pausas.reanudar(store, runner, tid, ahora, reglas=reglas.pausa)
        except Exception:
            log.exception("%s: no se pudo reanudar", tid)
            hecho["fallidas"].append(tid)
            continue
        if r.get("reanudada"):
            hecho["reanudadas"].append(tid)


async def poner(
    store: Store,
    runner: Any,
    pedido: Any,
    ahora: datetime,
    by: str,
    conocidos: list[str],
    *,
    parar_scope: pausas.PararScope | None = None,
    reglas: Reglas = REGLAS,
) -> dict[str, Any]:
    """Pasa al modo `pedido`. `ValueError` si no es uno de `MODOS`. Devuelve qué hizo; si alguna
    tarea no se pudo reanudar, queda en `fallidas`, sigue pausada y no se abre el grifo; si no se
    pudo parar, queda en `sinParar` y se arregla pidiendo «total» otra vez."""
    if pedido not in MODOS:
        raise ValueError(i18n.t("El modo tiene que ser uno de: {0}").format(", ".join(MODOS)))
    hecho: dict[str, Any] = {
        "modo": pedido,
        "pausadas": [],
        "reanudadas": [],
        "fallidas": [],
        "sinParar": [],
    }
    if pedido == "encendido":
        # Primero se reanuda lo parado y después se abre el grifo: así el lanzador no llena los
        # huecos antes de que vuelvan las reanudadas (y no pasan del máximo de tareas a la vez).
        await _reanudar_las_del_apagado(store, runner, ahora, hecho, reglas)
        if hecho["fallidas"]:
            hecho["modo"] = modo(store)
            return hecho
        bloqueos.guardar(store, {"todo": False}, ahora, by, conocidos)
        _guardar_modo(store, "encendido", ahora, by)
        return hecho
    # Primero se cierra el grifo y después se para lo que corre: así el lanzador no arranca nada
    # entre medias.
    bloqueos.guardar(store, {"todo": True}, ahora, by, conocidos)
    if pedido == "suave":
        # De «total» a «suave»: lo que el apagado total paró vuelve a correr
        # (suave = lo que corría termina).
        await _reanudar_las_del_apagado(store, runner, ahora, hecho, reglas)
        _guardar_modo(store, "suave", ahora, by)
        return hecho
    _guardar_modo(store, "total", ahora, by)  # antes de parar: el lanzador ya no abre revisiones
    for tid in _corriendo(store):
        try:
            await pausas.pausar(
                store,
                runner,
                tid,
                ahora,
                motivo=reglas.motivo,
                parar_scope=parar_scope,
                reglas=reglas.pausa,
                manda=False,
            )
            hecho["pausadas"].append(tid)
        except (KeyError, ValueError):
            continue  # una tarea que ya no existe o ya entregó (en revisión) no se pausa
        except Exception:
            log.exception("%s: no se pudo parar", tid)
            hecho["sinParar"].append(tid)
    hecho["cortadas"], fallos = await cortar_revisiones(store, runner, ahora, by, parar_scope)
    hecho["sinParar"] += fallos
    return hecho
