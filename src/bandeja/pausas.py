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
from datetime import datetime, timedelta
from typing import Any

from bandeja import atascos, ciclo, directivas, i18n
from bandeja.linea import anadir, entrada, iso
from bandeja.store import DELETE, Doc, Store, VersionConflict
from bandeja.tareas import estado, instante_o_none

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
    # Quién firma la pausa y la vuelta: la persona, o el código si lo hace solo
    por: str = POR
    # La pausa se escribe antes de parar los runs: si el proceso muere entretanto, queda apuntada
    antes_de_parar: bool = False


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


def _runs_vivos(store: Store, sid: str) -> list[Doc]:
    runs = store.query("runs", [("session", "==", sid)], sin=("steps",))
    return [d for d in runs if d["data"].get("status") in ciclo.VIVOS]


def sumar(store: Store, tid: str, sesiones: list[str], detenidos: list[str]) -> None:
    """Añade a la pausa de `tid` lo que otro paró: sus conversaciones y sus runs. Sin pausa (ya se
    quitó mientras se paraba, o la tarea está cerrada) los marca, como al quitarla."""
    if (doc := store.get(COLECCION, tid)) is None:
        for rid in detenidos:
            if (run := store.get("runs", rid)) is not None:
                store.update("runs", rid, {"porPausa": True}, run["version"])
        return
    datos = doc["data"]
    suma = {"sessions": list(dict.fromkeys([*(datos.get("sessions") or []), *sesiones]))}
    if "runs" in datos:  # una pausa antigua se deduce por las horas: sin la lista
        suma["runs"] = list(dict.fromkeys([*(datos["runs"] or []), *detenidos]))
    if any(suma[k] != (datos.get(k) or []) for k in suma):
        store.update(COLECCION, tid, suma, doc["version"])


async def parar_runs(
    store: Store,
    runner: Any,
    tid: str,
    parar_scope: PararScope | None = None,
    *,
    vivas: list[str] | None = None,
    sin_parar: list[str] | None = None,
    detenidos: list[str] | None = None,
) -> int:
    """Para el run de cada sesión viva de la tarea (y su scope de systemd). Devuelve cuántos
    runs paró. Lo usan pausar y cancelar. En `sin_parar` apunta los runs cuyo scope no se pudo
    parar, y en `detenidos`, los que estaban vivos justo antes de parar su sesión."""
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
        for d in _runs_vivos(store, sid):
            if detenidos is not None:
                detenidos.append(d["id"])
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


def motivo_de(pausa: Mapping[str, Any]) -> str:
    """El motivo de una pausa en el idioma de la app. El de un veto o un objetivo parado lleva
    nombres dentro y se rehace de su `porQue`; si ya no es el de ese `porQue` (la persona pausó
    encima), manda `motivo`."""
    motivo = str(pausa.get("motivo") or "")
    causa = pausa.get("porQue")
    if causa and directivas.decir(causa, str) == motivo:
        return directivas.decir(causa)
    return i18n.t(motivo)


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
    manda: bool = True,
) -> dict[str, Any]:
    """Pausa la tarea `tid`. Idempotente: pausar lo ya pausado no cambia nada, salvo que la pausa
    la pusiera el código y esta sea de la persona (`manda`), que pasa a ser suya: la del código
    sigue sola. «Apagar todo» no manda, o al encender la reanudaría por encima del límite.
    `KeyError` si no existe; `ValueError` si ya entregó (está en revisión, no se pausa).
    `resumen` es lo que queda como última acción; sin él, dónde se reanuda."""
    doc = store.get("tasks", tid)
    if doc is None:
        raise KeyError(tid)
    previa = store.get(COLECCION, tid)
    suya = manda and reglas.por == POR
    if previa is not None:
        if suya and previa["data"].get("by", POR) != POR:
            de_ella = {"by": POR, "motivo": reglas.motivo if motivo is None else motivo}
            store.update(COLECCION, tid, de_ella, previa["version"])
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
    detenidos: list[str] = []
    if reglas.antes_de_parar:
        detenidos = [d["id"] for sid in vivas for d in _runs_vivos(store, sid)]
    else:
        parados = await parar_runs(
            store, runner, tid, parar_scope, vivas=vivas, detenidos=detenidos
        )
    at = iso(ahora)
    datos = {
        "task": tid,
        "scope": doc["data"].get("scope"),
        "sessions": guardadas,
        "runs": detenidos,  # los que detuvo esta pausa: `quitar` no marca ningún otro
        "at": at,
        "by": reglas.por,
        "motivo": reglas.motivo if motivo is None else motivo,
        **apuntado,
    }
    # Otra pausa pudo apuntarse mientras esta paraba: se suma a ella sin perder lo suyo
    if (cruzada := store.get(COLECCION, tid)) is None:
        store.set(COLECCION, tid, datos, None)
    else:
        if suya and cruzada["data"].get("by") != POR:
            # La del código sigue sola: si la persona también pausó, manda ella
            suyo = {"at": at, "by": POR, "motivo": datos["motivo"], **apuntado}
            store.update(COLECCION, tid, suyo, cruzada["version"])
        sumar(store, tid, guardadas, detenidos)
    if reglas.antes_de_parar:
        nuevos: list[str] = []
        parados = await parar_runs(store, runner, tid, parar_scope, vivas=vivas, detenidos=nuevos)
        sumar(store, tid, guardadas, nuevos)  # lo que entró entre apuntarla y parar
    if resumen is None:
        resumen = _resumen(sesion_a_reanudar(store, guardadas), reglas)
    a_la_cola(store, tid, at, resumen, reglas)
    return {"pausada": True, "parados": parados, "sesiones": guardadas}


def a_la_cola(store: Store, tid: str, at: str, resumen: str, reglas: Reglas) -> None:
    """De `running` a `frontier` sin lane; otro estado se deja como está."""
    for _ in range(3):
        doc = store.get("tasks", tid)
        if doc is None or estado(doc["data"]) != "running":
            return
        try:
            timeline = anadir(doc["data"].get("timeline"), entrada(at, "frontier", reglas.por))
        except (KeyError, TypeError, ValueError):
            log.exception("%s: timeline ilegible", tid)
            timeline = None
        cambios: dict[str, Any] = {
            "status": "frontier",
            "lane": {DELETE: True},
            "updatedAt": at,
            "lastAction": {"at": at, "by": reglas.por, "summary": resumen},
        }
        if timeline is not None:
            cambios["timeline"] = timeline
        try:
            reglas.soltar(store, tid, cambios, doc["version"], at)
            return
        except VersionConflict:
            continue
    raise VersionConflict("tasks", tid, None)


def quitar(store: Store, tid: str, pausa: Doc) -> None:
    """El único sitio por el que se quita una pausa que se levanta, se reanude o no. Antes marca
    lo que ella detuvo (`porPausa`): no es que la persona parase la tarea. Sin la marca, quitada la
    pausa, nadie la volvería a coger nunca (`ciclo.la_paro`)."""
    detenidos = pausa["data"].get("runs")
    antes = instante_o_none(pausa["data"].get("at"))
    sesiones = list(pausa["data"].get("sessions") or [])
    for d in store.list_in("runs", "session", sesiones, sin=("steps",)) if sesiones else []:
        if d["data"].get("status") != "stopped":
            continue
        if detenidos is not None:
            suyo = d["id"] in detenidos
        else:  # una pausa de una versión anterior: se deduce por las horas
            creado = instante_o_none(d["data"].get("createdAt"))
            acabado = instante_o_none(d["data"].get("endedAt"))
            # Ni lo parado antes de la pausa ni lo mandado con ella ya puesta
            suyo = not antes or not (
                (acabado and acabado < antes) or (creado and creado >= antes + timedelta(seconds=1))
            )
        if suyo:
            store.update("runs", d["id"], {"porPausa": True}, d["version"])
    store.delete(COLECCION, tid, pausa["version"])


async def reanudar(
    store: Store, runner: Any, tid: str, ahora: datetime, *, reglas: Reglas = REGLAS
) -> dict[str, Any]:
    """Reanuda la tarea `tid`. Sin pausa, no hace nada. Sin sesión guardada (o si la tarea ya no
    está en `frontier`, o ya corre en ella otra conversación), solo borra la pausa: la recogerá el
    lanzador."""
    pausa = store.get(COLECCION, tid)
    if pausa is None:
        return {"reanudada": False, "sesion": None}
    doc = store.get("tasks", tid)
    sid = sesion_a_reanudar(store, list(pausa["data"].get("sessions") or []))
    if (
        doc is None
        or sid is None
        or estado(doc["data"]) != "frontier"
        # La que se va a reanudar no cuenta: escribirle no pone a nadie más en la tarea
        or atascos.Presencia(store).corriendo({**doc["data"], "id": tid}, salvo=sid)
    ):
        quitar(store, tid, pausa)
        return {"reanudada": False, "sesion": None}
    previo = doc["data"]
    at = iso(ahora)
    try:
        timeline = anadir(previo.get("timeline"), entrada(at, "running", reglas.por))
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
            "by": reglas.por,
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
        a_la_cola(store, tid, at, i18n.t(reglas.textos.fallo), reglas)
        raise
    quitar(store, tid, pausa)
    return {"reanudada": True, "sesion": sid}
