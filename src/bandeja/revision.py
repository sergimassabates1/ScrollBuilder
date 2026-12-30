"""La revisión de una entrega: la mira alguien distinto de quien la hizo.

Quien trabaja una tarea no la cierra: la deja en `running` con `lane.entregada` (la hora). Aquí
están las piezas que encuentran esas entregas, pasan el `lane` a quien revisa y abren su sesión.
La lectura sale del tablero, así que también sirve tras un reinicio: la entrega sin revisión se
encuentra sola.

El `lane` pasa a quien revisa (`by`, nota, latido nuevo); `lane.session` sigue siendo la del run
de trabajo, y la revisión se encuentra por sus sesiones (`review: <id>`).

Tope contra bucles: como mucho `MAX_REVISIONES` sesiones de revisión por tarea y por «trabajo»,
que es el `lane.session` del run que la trabajó (cada sesión de revisión apunta el suyo en
`trabajo`). Si una revisión mal hecha escribe otro `lane.entregada`, el trabajo es el mismo y el
contador sigue; solo lo reinicia otro run de trabajo. Sin `lane.session`, el trabajo es «ninguno»
y cuentan todas las revisiones que tampoco lo tuvieron.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from bandeja import i18n, modelos
from bandeja.ciclo import VIVOS, Runner, ultimos_runs
from bandeja.linea import iso
from bandeja.store import DELETE, Store, VersionConflict
from bandeja.tareas import aceptada, estado

log = logging.getLogger(__name__)

TIPO = "supervision"  # el modelo es el de Ajustes para supervisión y revisión
MAX_REVISIONES = 3
SKILL = "bandeja:revisar-tarea"


@dataclass(frozen=True)
class Textos:
    """Lo que la revisión deja escrito. `titulo` y `display` admiten `{tid}`."""

    por: str = "planificador"  # firma de `lastAction`; uno de los neutrales
    nota: str = field(default_factory=lambda: i18n.t("en revisión"))
    lanzada: str = field(default_factory=lambda: i18n.t("Revisión lanzada sola"))
    titulo: str = field(default_factory=lambda: i18n.t("Revisión {tid}"))
    display: str = field(default_factory=lambda: i18n.t("Revisión · {tid}"))


def revisor(scope: str, task: Mapping[str, Any]) -> str:
    """Quién revisa de serie: un responsable propio de la revisión, nunca el de la tarea. No es
    un rol de área, así que tampoco hereda el agente de quien la hizo."""
    de_serie = f"{scope}-revisor"
    return f"{de_serie}-2" if task.get("owner") == de_serie else de_serie


def prompt_de(task: str) -> str:
    return f"/{SKILL} {task}"


@dataclass(frozen=True)
class Entrega:
    """Una tarea entregada sin revisión viva ni run de trabajo vivo."""

    scope: str
    task: str
    entregada: Any  # el `lane.entregada` leído: si cambia, ya no es esta entrega
    intentos: int  # sesiones de revisión que ya tuvo este mismo trabajo
    data: dict[str, Any]


@dataclass(frozen=True)
class Pendientes:
    entregas: tuple[Entrega, ...]  # por id de tarea
    revisando: int  # sesiones de revisión con un run en cola o en marcha, de cualquier tarea


def _no_hacer(store: Store, entrega: Entrega, ahora: datetime) -> None:
    return None


@dataclass(frozen=True)
class Reglas:
    """Lo propio de cada instalación."""

    textos: Textos = field(default_factory=Textos)
    revisor: Callable[[str, Mapping[str, Any]], str] = revisor  # (scope, tarea) → responsable
    prompt: Callable[[str], str] = prompt_de
    marcas: Mapping[str, Any] = field(default_factory=dict)  # más campos de la sesión
    # La entrega llegó al tope: se llama en cada pasada mientras siga así, así que quien escriba
    # algo tiene que mirar antes si ya lo hizo. De serie no toca nada.
    al_tope: Callable[[Store, Entrega, datetime], None] = _no_hacer
    modelo_fijo: bool = False  # la sesión se queda en el modelo con el que nace (Claude)


def entregada_en(task: Mapping[str, Any]) -> Any:
    """El `lane.entregada` de una tarea en `running`; None si no está entregada."""
    lane = task.get("lane")
    if estado(task) != "running" or not isinstance(lane, dict):
        return None
    return lane.get("entregada") or None


def trabajo_de(task: Mapping[str, Any]) -> str | None:
    """La sesión del run que trabajó la tarea (`lane.session`), si la apuntó."""
    lane = task.get("lane")
    return (lane.get("session") or None) if isinstance(lane, dict) else None


def pendientes(store: Store) -> Pendientes:
    """Las entregas que esperan revisión."""
    entregadas = {
        d["id"]: d["data"]
        for d in store.list("tasks")
        # lo que la persona ya aceptó no se revisa: espera a publicarse
        if entregada_en(d["data"]) is not None and not aceptada(d["data"])
    }
    revisiones: dict[str, list[tuple[str, Any]]] = {}  # tarea -> [(sesión, trabajo)]
    for x in store.list("sessions"):
        if x["data"].get("review") and not x["data"].get("cortada"):  # cortada: apagado total
            revisiones.setdefault(str(x["data"]["review"]), []).append(
                (x["id"], x["data"].get("trabajo") or None)
            )
    trabajos = {tid: trabajo_de(t) for tid, t in entregadas.items()}
    sids = [sid for lista in revisiones.values() for sid, _ in lista]
    ultimo = ultimos_runs(store, [*sids, *(s for s in trabajos.values() if s)])

    def viva(sid: str) -> bool:
        return (ultimo.get(sid) or {}).get("status") in VIVOS

    out: list[Entrega] = []
    for tid in sorted(entregadas):
        task = entregadas[tid]
        propias = revisiones.get(tid, [])
        if any(viva(sid) for sid, _ in propias) or viva(trabajos.get(tid) or ""):
            continue  # ya se revisa, o el run de trabajo aún no ha acabado de escribir
        intentos = sum(w == trabajos.get(tid) for _, w in propias)
        scope = str(task.get("scope"))
        out.append(Entrega(scope, tid, entregada_en(task), intentos, task))
    return Pendientes(tuple(out), sum(viva(sid) for sid in sids))


async def lanzar(
    store: Store,
    runner: Runner,
    scope: str,
    tid: str,
    entregada: Any,
    ahora: datetime,
    *,
    reglas: Reglas | None = None,
) -> str | None:
    """Pasa el `lane` a quien revisa con `if_version`, abre su sesión y arranca el run. Devuelve
    None si la lanzó o el motivo por el que no; si algo falla tras tomar el `lane`, lo deja como
    estaba (la sesión que quedó cuenta para el tope de intentos)."""
    r = reglas or Reglas()
    t = r.textos
    doc = store.get("tasks", tid)
    if doc is None:
        return i18n.t("ya no está en revisión")
    previo = doc["data"]
    lane = previo.get("lane")
    if (
        previo.get("scope") != scope
        or entregada_en(previo) != entregada
        or not isinstance(lane, dict)
    ):
        return i18n.t("ya no está en revisión")
    at = iso(ahora)
    owner = r.revisor(scope, previo)
    cambios = {
        "lane": {**lane, "by": owner, "note": t.nota, "beatAt": at},
        "updatedAt": at,
        "lastAction": {"at": at, "by": t.por, "summary": t.lanzada},
    }
    try:
        store.update("tasks", tid, cambios, doc["version"])
    except VersionConflict:
        return i18n.t("conflicto de versión al reclamar")
    try:
        sid = runner.new_session(
            scope,
            t.titulo.format(tid=tid),
            tid,
            owner,
            model=modelos.modelo_de_tipo(store, TIPO, scope),
        )
        sesion = store.get("sessions", sid)
        if sesion is None:
            raise KeyError(i18n.t("sesión {0} sin documento").format(sid))
        marcas = {
            "review": tid,
            "auto": True,
            "entregada": entregada,
            "trabajo": trabajo_de(previo),
            **r.marcas,
        }
        store.update("sessions", sid, marcas, sesion["version"])
        # Sin `modelo_fijo`, el modelo sigue a Ajustes en cada run
        modelos.marcar_sesion(store, sid, TIPO, auto=not r.modelo_fijo)
        await runner.start(sid, r.prompt(tid), display=t.display.format(tid=tid))
    except Exception as exc:
        log.exception(i18n.t("%s: no se pudo lanzar la revisión"), tid)
        devolver(store, tid, previo)
        return i18n.t("no se pudo lanzar: {0}").format(exc)
    return None


def devolver(store: Store, tid: str, previo: Mapping[str, Any]) -> None:
    """La revisión no llegó a arrancar: deja el `lane` como estaba (`previo`). No lanza
    excepción: se llama ya desde un fallo."""
    try:
        doc = store.get("tasks", tid)
        if doc is not None:
            campos = ("lane", "updatedAt", "lastAction")
            cambios: dict[str, Any] = {k: previo.get(k, {DELETE: True}) for k in campos}
            store.update("tasks", tid, cambios, doc["version"])
    except Exception:
        log.exception(i18n.t("%s: no se pudo devolver el lane a su estado"), tid)


@dataclass(frozen=True)
class Resultado:
    scope: str
    task: str
    accion: Literal["lanzada", "saltada", "agotada"]
    motivo: str | None = None


async def revisar(
    store: Store,
    runner: Runner,
    ahora: datetime,
    *,
    scopes: Collection[str],
    reglas: Reglas | None = None,
) -> list[Resultado]:
    """Lanza la revisión de cada entrega pendiente. `scopes` son los proyectos que `runner` puede
    abrir: las entregas de otros se saltan. Ni frena por gasto ni reparte huecos: eso es de quien
    llama."""
    r = reglas or Reglas()
    out: list[Resultado] = []
    for e in pendientes(store).entregas:
        if e.scope not in scopes:
            out.append(Resultado(e.scope, e.task, "saltada", i18n.t("sin repo")))
        elif e.intentos >= MAX_REVISIONES:
            r.al_tope(store, e, ahora)
            out.append(Resultado(e.scope, e.task, "agotada"))
        else:
            fallo = await lanzar(store, runner, e.scope, e.task, e.entregada, ahora, reglas=r)
            accion: Literal["lanzada", "saltada"] = "saltada" if fallo else "lanzada"
            out.append(Resultado(e.scope, e.task, accion, fallo))
    return out
