"""Pausar y reanudar una tarea a medias.

Pausar para el run de cada conversación viva de la tarea (y su scope de systemd, para que no queden
procesos ocupando memoria), apunta la pausa en `pausas/<taskId>` (`{task, scope, sessions, at, by,
motivo}`) y pasa la tarea de `running` a `frontier` sin lane: nadie la arranca hasta que se reanude.
Reanudar la devuelve a `running` y manda un mensaje a la MISMA conversación, que sigue donde lo
dejó; no es un lanzamiento nuevo, así que no cuenta para los topes de intentos.

Lo propio de cada instalación (sus textos, un turno de GPU que soltar y devolver) entra por
`Reglas`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from bandeja import ciclo, i18n
from bandeja.linea import anadir, entrada, iso
from bandeja.store import DELETE, Store, VersionConflict
from bandeja.tareas import estado

log = logging.getLogger(__name__)

COLECCION = "pausas"
POR = "yo"
PararScope = Callable[[str], Awaitable[bool | None]]  # False: no se pudo


@dataclass(frozen=True)
class Textos:
    """Lo que se le dice a Claude al reanudar y lo que queda escrito en la tarea."""

    mensaje: str = (
        "La persona pausó esta tarea ({id}) y ahora la reanuda: sigue donde lo dejaste, con las "
        "mismas reglas. Al pausar se cerraron tus procesos en segundo plano: vuelve a arrancar los "
        "que necesites."
    )
    se_reanuda_en: str = "En pausa; se reanuda en la misma conversación"
    se_reanuda_a_mano: str = "En pausa; se reanuda a mano"
    donde: str = "reanudada"
    nota: str = "reanudada por la persona"
    reanudada: str = "Reanudada en la misma conversación"
    display: str = "Reanudada · {0}"
    fallo: str = "La reanudación falló: sigue en pausa"


def _nada(store: Store, tid: str) -> dict[str, Any]:
    return {}


def _sin_aviso(store: Store, tid: str, owner: str, at: str, pausa: Mapping[str, Any]) -> str:
    return ""


def _escribir(store: Store, tid: str, cambios: dict[str, Any], version: int, at: str) -> None:
    store.update("tasks", tid, cambios, version)


@dataclass(frozen=True)
class Reglas:
    motivo: str = "pausada por la persona"
    textos: Textos = field(default_factory=Textos)
    # Campos de más de la pausa, leídos antes de parar nada (p. ej. el turno de GPU que tenía)
    apuntar: Callable[[Store, str], dict[str, Any]] = _nada
    # (store, tid, owner, at, datos de la pausa) → texto que se añade al mensaje de reanudación
    al_reanudar: Callable[[Store, str, str, str, Mapping[str, Any]], str] = _sin_aviso
    # Cómo se escribe la tarea que sale de `running`
    soltar: Callable[[Store, str, dict[str, Any], int, str], None] = _escribir
    # `origen` del run de reanudación (quién cuenta que lo lanzó); None, ninguno
    origen: str | None = None


REGLAS = Reglas()


async def parar_scope_systemd(run_id: str, prefijo: str = "bandeja-run-") -> bool:
    """Para el scope de systemd del run: mata lo que haya dejado `claude` (servidores o comandos en
    segundo plano) y libera la memoria de verdad. Un scope que ya no existe no es un error.
    False si no se pudo ni intentar (sin `systemctl`, o no contesta)."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "systemctl",
            "--user",
            "stop",
            f"{prefijo}{run_id}.scope",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(proc.wait(), 20)
    except (OSError, TimeoutError):
        log.warning("no se pudo parar el scope %s%s", prefijo, run_id)
        return False
    return True


def _scopes_de(run: dict[str, Any], rid: str) -> list[str]:
    """Los scopes de systemd que hay que parar por un run vivo: el suyo y, si es un mensaje
    inyectado en un `claude` que ya corría, el del proceso que lo ejecuta: ahí es donde
    quedan los hijos en segundo plano (servidores, entrenamientos)."""
    proceso = run.get("proceso")
    if run.get("inyectado") and isinstance(proceso, str) and proceso and proceso != rid:
        return [rid, proceso]
    return [rid]


def _sesiones_de(store: Store, tid: str) -> dict[str, dict[str, Any]]:
    return {d["id"]: d["data"] for d in store.list("sessions") if d["data"].get("task") == tid}


def _orden(sesiones: dict[str, dict[str, Any]], ids: list[str]) -> list[str]:
    """De más antigua a más reciente."""
    return sorted(ids, key=lambda s: (str(sesiones[s].get("createdAt") or ""), s))


def sesion_a_reanudar(store: Store, sesiones: list[str]) -> str | None:
    """La sesión de trabajo más reciente de la pausa (la del lanzador si hay); si no, la más
    reciente que siga existiendo."""
    datos = {s: d for s in sesiones if (d := store.get("sessions", s)) is not None}
    if not datos:
        return None
    planas = {s: d["data"] for s, d in datos.items()}
    ordenadas = _orden(planas, list(planas))
    trabajo = [s for s in ordenadas if planas[s].get("launcher")]
    return (trabajo or ordenadas)[-1]


async def parar_runs(
    store: Store,
    runner: Any,
    tid: str,
    parar_scope: PararScope | None = None,
    *,
    vivas: list[str] | None = None,
    sin_parar: list[str] | None = None,
) -> int:
    """Para el run de cada sesión viva de la tarea (y su scope de systemd). Devuelve cuántos
    runs paró. Lo usan pausar y cancelar. En `sin_parar` apunta los runs cuyo scope no se pudo
    parar."""
    if vivas is None:
        sesiones = _sesiones_de(store, tid)
        ultimos = ciclo.ultimos_runs(store, list(sesiones))
        vivas = _orden(
            sesiones,
            [s for s in sesiones if (ultimos.get(s) or {}).get("status") in ciclo.VIVOS],
        )
    parados = 0
    for sid in vivas:
        # Los runs vivos se anotan antes de parar: `stop` los deja en `stopped`.
        scopes: list[str] = []
        for d in store.query("runs", [("session", "==", sid)], sin=("steps",)):
            if d["data"].get("status") in ciclo.VIVOS:
                scopes += [x for x in _scopes_de(d["data"], d["id"]) if x not in scopes]
        parados += int(await runner.stop(sid))
        if parar_scope is not None:
            for rid in scopes:
                if await parar_scope(rid) is False and sin_parar is not None:
                    sin_parar.append(rid)
    return parados


def _resumen(sid: str | None, reglas: Reglas) -> str:
    if sid:
        return i18n.t(reglas.textos.se_reanuda_en).format(sid)
    return i18n.t(reglas.textos.se_reanuda_a_mano)


async def pausar(
    store: Store,
    runner: Any,
    tid: str,
    ahora: datetime,
    *,
    motivo: str | None = None,
    parar_scope: PararScope | None = None,
    reglas: Reglas = REGLAS,
    resumen: str | None = None,
) -> dict[str, Any]:
    """Pausa la tarea `tid`. Idempotente: pausar lo ya pausado no cambia nada. `KeyError` si no
    existe; `ValueError` si ya entregó (está en revisión, no se pausa). `resumen` es lo que queda
    como última acción; sin él, dónde se reanuda."""
    doc = store.get("tasks", tid)
    if doc is None:
        raise KeyError(tid)
    previa = store.get(COLECCION, tid)
    if previa is not None:
        return {
            "pausada": True,
            "parados": 0,
            "sesiones": list(previa["data"].get("sessions") or []),
        }
    lane = doc["data"].get("lane")
    if estado(doc["data"]) == "running" and isinstance(lane, dict) and lane.get("entregada"):
        raise ValueError(i18n.t("{0} ya entregó y está en revisión: no se pausa").format(tid))
    sesiones = _sesiones_de(store, tid)
    ultimos = ciclo.ultimos_runs(store, list(sesiones))
    vivas = _orden(
        sesiones, [s for s in sesiones if (ultimos.get(s) or {}).get("status") in ciclo.VIVOS]
    )
    # Las sesiones de la pausa: las vivas (que se paran) y, si no hay ninguna, la última de trabajo
    # (la tarea estaba a medias sin proceso: se retoma en esa).
    ultima = sesion_a_reanudar(store, list(sesiones)) if sesiones else None
    guardadas: list[str] = vivas or ([ultima] if ultima else [])
    # Antes de parar nada: parar los runs puede tardar (hasta ~20 s por scope) y en ese rato lo
    # que se apunta puede cambiar.
    apuntado = reglas.apuntar(store, tid)
    parados = await parar_runs(store, runner, tid, parar_scope, vivas=vivas)
    at = iso(ahora)
    store.set(
        COLECCION,
        tid,
        {
            "task": tid,
            "scope": doc["data"].get("scope"),
            "sessions": guardadas,
            "at": at,
            "by": POR,
            "motivo": reglas.motivo if motivo is None else motivo,
            **apuntado,
        },
        None,
    )
    if resumen is None:
        resumen = _resumen(sesion_a_reanudar(store, guardadas), reglas)
    _frontier(store, tid, at, resumen, reglas)
    return {"pausada": True, "parados": parados, "sesiones": guardadas}


def _frontier(store: Store, tid: str, at: str, resumen: str, reglas: Reglas) -> None:
    """De `running` a `frontier` sin lane; otro estado se deja como está."""
    for _ in range(3):
        doc = store.get("tasks", tid)
        if doc is None or estado(doc["data"]) != "running":
            return
        try:
            timeline = anadir(doc["data"].get("timeline"), entrada(at, "frontier", POR))
        except (KeyError, TypeError, ValueError):
            log.exception("%s: timeline ilegible", tid)
            timeline = None
        cambios: dict[str, Any] = {
            "status": "frontier",
            "lane": {DELETE: True},
            "updatedAt": at,
            "lastAction": {"at": at, "by": POR, "summary": resumen},
        }
        if timeline is not None:
            cambios["timeline"] = timeline
        try:
            reglas.soltar(store, tid, cambios, doc["version"], at)
            return
        except VersionConflict:
            continue
    raise VersionConflict("tasks", tid, None)


async def reanudar(
    store: Store, runner: Any, tid: str, ahora: datetime, *, reglas: Reglas = REGLAS
) -> dict[str, Any]:
    """Reanuda la tarea `tid`. Sin pausa, no hace nada. Sin sesión guardada (o si la tarea ya no
    está en `frontier`), solo borra la pausa: la recogerá el lanzador."""
    pausa = store.get(COLECCION, tid)
    if pausa is None:
        return {"reanudada": False, "sesion": None}
    doc = store.get("tasks", tid)
    sid = sesion_a_reanudar(store, list(pausa["data"].get("sessions") or []))
    if doc is None or sid is None or estado(doc["data"]) != "frontier":
        store.delete(COLECCION, tid, pausa["version"])
        return {"reanudada": False, "sesion": None}
    previo = doc["data"]
    at = iso(ahora)
    try:
        timeline = anadir(previo.get("timeline"), entrada(at, "running", POR))
    except (KeyError, TypeError, ValueError):
        log.exception("%s: timeline ilegible", tid)
        timeline = None
    cambios: dict[str, Any] = {
        "status": "running",
        "lane": {
            "by": str(previo.get("owner") or POR),
            "where": i18n.t(reglas.textos.donde),
            "note": i18n.t(reglas.textos.nota),
            "beatAt": at,
            "session": sid,
        },
        "updatedAt": at,
        "lastAction": {
            "at": at,
            "by": POR,
            "summary": i18n.t(reglas.textos.reanudada).format(sid),
        },
    }
    if timeline is not None:
        cambios["timeline"] = timeline
    store.update("tasks", tid, cambios, doc["version"])  # VersionConflict: nada cambió, a repetir
    try:
        owner = str(previo.get("owner") or POR)
        aviso = reglas.al_reanudar(store, tid, owner, at, pausa["data"])
        await runner.start(
            sid,
            i18n.t(reglas.textos.mensaje).format(id=tid) + aviso,
            display=i18n.t(reglas.textos.display).format(tid),
            **({"origen": reglas.origen} if reglas.origen else {}),
        )
    except Exception:
        log.exception("%s: no se pudo reanudar la sesión %s", tid, sid)
        _frontier(store, tid, at, i18n.t(reglas.textos.fallo), reglas)
        raise
    store.delete(COLECCION, tid, pausa["version"])
    return {"reanudada": True, "sesion": sid}
