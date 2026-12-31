"""El ciclo de una tarea que arranca sola: reclamarla, abrir su sesión, seguir su latido y
devolverla cuando el run acaba sin entregar.

Aquí no se decide qué arrancar ni cuándo (la regla «lista» está en `bandeja.tareas`): son las
piezas que escriben. Lo que depende de cada instalación (cómo se firma, qué se libera junto a la
tarea, qué tareas no se devuelven nunca) entra por `Reglas`.

El latido de una tarea en marcha es `lane.beatAt` (`bandeja.tareas.lane_vivo`); quien la trabaja
lo renueva y deja `lane.entregada` al entregar. Una tarea entregada ya no se devuelve.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from bandeja import i18n, modelos, uso
from bandeja.esperas import esperando_del_store, pregunta_viva
from bandeja.linea import anadir, entrada, iso
from bandeja.store import DELETE, Store, VersionConflict, Write
from bandeja.tareas import estado, instante_o_none, por_revisar

log = logging.getLogger(__name__)

VIVOS = ("queued", "running")
TERMINADOS = ("done", "failed")
# Un run «stopped» (el usuario lo paró) no es el final del trabajo: puede retomarlo en la misma
# sesión. Solo cuenta como terminado pasado este margen sin que haya otro run.
MARGEN_STOPPED = timedelta(hours=1)
# Una sesión que se cortó (error, tareas de fondo cortadas) y nadie reanudó: la app reanuda sola
# las cortadas en los primeros minutos; pasado este margen sin un run nuevo, la tarea vuelve a
# `frontier` en vez de esperar las 24 h del latido.
GRACIA_HUERFANA = timedelta(minutes=10)
LOG_ENTREGAS = 5  # `deliverableLog` guarda como mucho las 5 últimas


@dataclass(frozen=True)
class Textos:
    """Lo que el ciclo deja escrito en el tablero."""

    por: str = "planificador"  # firma de `timeline` y `lastAction`; uno de los neutrales
    donde: str = "run automático"
    nota: str = "lanzada sola"
    lanzada: str = "Lanzada sola"
    cierre: str = (
        "Al terminar no la cierres: escribe el entregable y su comprobación y pon "
        "`lane.entregada` con la hora."
    )
    sin_entrega: str = "El run terminó sin entrega"  # resumen al devolverla
    cortado: str = "Run cortado: {motivo}"
    huerfana: str = "su sesión se cortó y nadie la reanudó"  # motivo del corte
    # El entregable parcial de un run cortado; admiten `{motivo}` y `{sid}`.
    parcial_hecho: str = (
        "Nada comprobado: el run se cortó ({motivo}). Lo que avanzó está en los ficheros del "
        "proyecto y en el hilo de la sesión {sid}."
    )
    parcial_falta: str = "La tarea no se terminó: hay que retomarla desde ese hilo ({sid})."
    parcial_como: str = "Corte automático: no se ejecutó la comprobación."


def _nada_mas(store: Store, tid: str, at: str) -> list[Write]:
    return []


def _ninguna(task: dict[str, Any]) -> bool:
    return False


def _no_hacer(store: Store, tid: str, at: str) -> None:
    return None


def _nunca(tid: str) -> bool:
    return False


@dataclass(frozen=True)
class Reglas:
    """Lo propio de cada instalación."""

    textos: Textos = field(default_factory=Textos)
    # Escrituras que van en la misma transacción al soltar la tarea (un turno que tuviera tomado):
    # si la tarea no se puede escribir, tampoco se hacen.
    al_soltar: Callable[[Store, str, str], list[Write]] = _nada_mas
    # La tarea se queda porque su conversación espera al usuario.
    al_esperar: Callable[[Store, str, str], None] = _no_hacer
    # Tareas sin fin (un servicio): su sesión cortada no las devuelve.
    es_servicio: Callable[[dict[str, Any]], bool] = _ninguna
    # La tarea solo espera a que se publique su cambio (`bandeja.cola`): no se devuelve.
    retenida: Callable[[str], bool] = _nunca


class Runner(Protocol):
    """Lo que el ciclo necesita de quien ejecuta las conversaciones (`bandeja.runner.Runner`)."""

    def new_session(
        self, scope: str, title: str, task_id: str | None, owner: str, model: str | None = None
    ) -> str: ...

    async def start(self, session_id: str, prompt: str, display: str | None = None) -> str: ...


def fecha(valor: Any) -> datetime | None:
    """El instante de un campo ISO 8601 (sin zona, en UTC); None si no hay o no vale."""
    d = uso.fecha(valor) if valor else None
    return d.replace(tzinfo=UTC) if d is not None and d.tzinfo is None else d


# --- qué está en marcha --------------------------------------------------------------------------


def la_paro(run: Mapping[str, Any]) -> bool:
    """Si ese run lo paró la persona: no cuenta lo que detuvo una pausa que ya se levantó."""
    return run.get("status") == "stopped" and not run.get("porPausa")


def ultimos_runs(store: Store, sesiones: list[str]) -> dict[str, dict[str, Any]]:
    """El run más reciente de cada sesión (las que no tienen run no salen)."""
    ultimo: dict[str, dict[str, Any]] = {}
    if not sesiones:
        return ultimo
    for d in store.list_in("runs", "session", sesiones, sin=("steps",)):
        sid = str(d["data"]["session"])
        previo = ultimo.get(sid)
        if previo is None or str(d["data"].get("createdAt") or "") >= str(
            previo.get("createdAt") or ""
        ):
            ultimo[sid] = d["data"]
    return ultimo


def en_marcha(store: Store) -> int:
    """Tareas en marcha ahora: sesiones con una tarea (`task`) cuyo último run está en cola o
    corriendo. Cuenta los runs automáticos, las revisiones y los chats a mano sobre una tarea; no
    las sesiones sin tarea."""
    # No se lee `runs` entero (cada uno lleva sus `steps`): primero los runs vivos, que dan las
    # sesiones candidatas, y después solo los runs de esas sesiones para saber cuál es el último.
    vivas = {
        str(d["data"]["session"])
        for d in store.list_in("runs", "status", list(VIVOS), sin=("steps",))
        if isinstance(d["data"].get("session"), str)
    }
    if not vivas:
        return 0
    ultimo = ultimos_runs(store, sorted(vivas))
    n = 0
    for sid in vivas:
        if (ultimo.get(sid) or {}).get("status") not in VIVOS:
            continue
        sesion = store.get("sessions", sid)
        if sesion is not None and isinstance(sesion["data"].get("task"), str):
            n += 1
    return n


def sesiones_de_trabajo(store: Store) -> dict[str, dict[str, Any]]:
    """Sesiones automáticas (`launcher`) que trabajan una tarea; las de revisión no lo son."""
    return {
        d["id"]: d["data"]
        for d in store.list("sessions")
        if d["data"].get("launcher") and isinstance(d["data"].get("task"), str)
    }


# --- reclamar y abrir la sesión ------------------------------------------------------------------


def prompt_de(task: Mapping[str, Any], extra: str = "", reglas: Reglas | None = None) -> str:
    """Contexto de la tarea (como al responder en la app), lo que añada quien la lanza y cómo
    entregarla."""
    r = reglas or Reglas()
    partes = [str(x) for x in (task.get("desc"), task.get("prompt"), extra) if x]
    v, entrega = task.get("veredicto"), task.get("deliverable")
    cortada = isinstance(entrega, dict) and entrega.get("verdict") == "parcial"
    if isinstance(v, dict) and v.get("accion") == "rehacer" and (not entrega or cortada):
        # Lo que dijo al mandarla rehacer; lo cierra una entrega nueva, no el parcial de un corte.
        dicho = i18n.t("El usuario la mandó rehacer y dijo: «{0}»")
        partes += [dicho.format(v["comentario"])] if v.get("comentario") else []
    cabecera = i18n.t("Contexto de la tarea {0} ({1}):").format(task.get("id"), task.get("title"))
    return "\n".join([cabecera, *partes]) + "\n\n" + i18n.t(r.textos.cierre)


def reclamar(
    store: Store,
    tid: str,
    doc: Mapping[str, Any],
    at: str,
    owner: str,
    *,
    reglas: Reglas | None = None,
    mas: Mapping[str, Any] | None = None,
) -> str | None:
    """Pasa a `running` con su `lane` la tarea tal como se leyó (`doc`), solo si nadie la cambió
    desde entonces. Devuelve None si la reclamó o el motivo por el que no; `mas` son campos que
    se escriben a la vez."""
    t = (reglas or Reglas()).textos
    previo = doc["data"]
    try:
        timeline = anadir(previo.get("timeline"), entrada(at, "running", t.por))
    except (KeyError, TypeError, ValueError):
        log.exception("%s: timeline ilegible", tid)
        return "timeline ilegible"
    cambios: dict[str, Any] = {
        "status": "running",
        "lane": {"by": owner, "where": i18n.t(t.donde), "note": t.nota, "beatAt": at},
        "timeline": timeline,
        "updatedAt": at,
        "lastAction": {"at": at, "by": t.por, "summary": i18n.t(t.lanzada)},
        **(mas or {}),
    }
    if not previo.get("startedAt"):
        cambios["startedAt"] = at
    try:
        store.update("tasks", tid, cambios, doc["version"])
    except VersionConflict:
        return i18n.t("conflicto de versión al reclamar")
    return None


def abrir_sesion(
    store: Store,
    runner: Runner,
    tid: str,
    *,
    scope: str,
    titulo: str,
    owner: str,
    modelo: str,
    tipo: str,
    auto: bool = True,
    mas: Mapping[str, Any] | None = None,
) -> str:
    """Crea la sesión de la tarea reclamada, la marca como automática (con `mas`), apunta su tipo
    de trabajo (`auto` False: el modelo se queda en el pedido) y la deja escrita en el `lane`.
    El run lo arranca quien llama, con `runner.start`."""
    sid = runner.new_session(scope, titulo, tid, owner, model=modelo)
    sesion = store.get("sessions", sid)
    if sesion is None:
        raise KeyError(i18n.t("sesión {0} sin documento").format(sid))
    marcas = {"launcher": True, "auto": True, **(mas or {})}
    store.update("sessions", sid, marcas, sesion["version"])
    modelos.marcar_sesion(store, sid, tipo, auto=auto)
    try:  # solo informativo: el run arranca aunque no quede apuntada
        doc = store.get("tasks", tid)
        if doc is not None:
            lane = {**(doc["data"].get("lane") or {}), "session": sid}
            store.update("tasks", tid, {"lane": lane}, doc["version"])
    except Exception:
        log.exception(i18n.t("%s: no se pudo apuntar la sesión en el lane"), tid)
    return sid


def deshacer_reclamo(
    store: Store,
    tid: str,
    previo: Mapping[str, Any],
    at: str,
    *,
    reglas: Reglas | None = None,
) -> None:
    """El run no llegó a arrancar: deja los campos como estaban antes de `reclamar` (`previo`) y
    el `timeline` apunta la vuelta. No lanza excepción: se llama ya desde un fallo."""
    por = (reglas or Reglas()).textos.por
    try:
        doc = store.get("tasks", tid)
        if doc is None:
            return
        # También `lastAction` y `updatedAt`: una acción reciente de otro actor la dejaría
        # fuera de las listas para arrancar 24 h.
        campos = ("status", "lane", "startedAt", "updatedAt", "lastAction")
        cambios: dict[str, Any] = {k: previo.get(k, {DELETE: True}) for k in campos}
        try:
            vuelta = entrada(at, estado(previo), por)
            cambios["timeline"] = anadir(doc["data"].get("timeline"), vuelta)
        except (KeyError, TypeError, ValueError):
            pass
        store.update("tasks", tid, cambios, doc["version"])
    except Exception:
        log.exception(i18n.t("%s: no se pudo devolver la tarea a su estado"), tid)


# --- el run acabó: devolver la tarea -------------------------------------------------------------


@dataclass(frozen=True)
class Devolucion:
    """Lo que pasó con una tarea que había que devolver: `fallo` None si se devolvió."""

    scope: str
    task: str
    fallo: str | None = None


def escribir(
    store: Store,
    tid: str,
    cambios: dict[str, Any],
    version: int,
    at: str,
    *,
    reglas: Reglas | None = None,
) -> None:
    """Escribe `cambios` en la tarea y lo de `al_soltar` en una sola transacción: con un
    `VersionConflict` en cualquiera de las escrituras no se hace ninguna."""
    r = reglas or Reglas()
    tarea: Write = {
        "op": "update",
        "collection": "tasks",
        "doc_id": tid,
        "data": cambios,
        "if_version": version,
    }
    store.batch([*r.al_soltar(store, tid, at), tarea])


def terminado(run: Mapping[str, Any] | None, ahora: datetime) -> bool:
    """El último run de la sesión acabó (`done` o `failed`), o lo pararon hace más de
    `MARGEN_STOPPED`."""
    estado_run = (run or {}).get("status")
    if estado_run in TERMINADOS:
        return True
    if estado_run != "stopped":
        return False
    fin = fecha((run or {}).get("endedAt")) or fecha((run or {}).get("createdAt"))
    return fin is None or ahora - fin >= MARGEN_STOPPED


def sesion_cortada(run: Mapping[str, Any], ahora: datetime, arranque: datetime) -> bool:
    """El último run de la sesión acabó cortado (falló o dejó tareas de fondo cortadas, con su
    «Reanudar») hace más de `GRACIA_HUERFANA`. Un run limpio no cuenta: terminó su turno; uno
    parado por el usuario (`stopped`), tampoco: es una pausa suya. La gracia cuenta como pronto
    desde `arranque` (cuándo arrancó el proceso que mira): tras un reinicio, la app aún tiene que
    reanudar las sesiones cortadas antes de darlas por perdidas."""
    estado_run = run.get("status")
    if not (estado_run == "failed" or (estado_run == "done" and run.get("reanudar"))):
        return False
    fin = fecha(run.get("endedAt"))
    return fin is not None and ahora - max(fin, arranque) >= GRACIA_HUERFANA


def parada_al_final(runs: Iterable[Mapping[str, Any]], dada: Any = None) -> bool:
    """Lo último que corrió en la tarea, en cualquiera de sus conversaciones, lo paró la persona.
    Una parada anterior a algo que se retomó, o a que la volviera a dar (`dada`), ya no cuenta."""
    ultimo = max(runs, key=lambda r: str(r.get("createdAt") or ""), default=None)
    if ultimo is None or not la_paro(ultimo):
        return False
    creado, cuando = instante_o_none(ultimo.get("createdAt")), instante_o_none(dada)
    return creado is None or cuando is None or cuando <= creado


def devolver_sin_entrega(
    store: Store, ahora: datetime, *, reglas: Reglas | None = None
) -> list[Devolucion]:
    """Tareas en `running` cuyo run automático ya acabó sin `lane.entregada`: vuelven a
    `frontier`. Solo la última sesión automática de cada tarea, y solo si el `lane` sigue siendo
    de ese run. Si esa sesión espera la respuesta del usuario, no: se queda como está hasta que
    conteste, para no rehacer el trabajo."""
    from bandeja import atascos  # tardío: atascos importa este módulo

    r = reglas or Reglas()
    t = r.textos
    sesiones = sesiones_de_trabajo(store)
    ultima: dict[str, str] = {}
    for sid, sesion in sorted(
        sesiones.items(), key=lambda x: (str(x[1].get("createdAt") or ""), x[0])
    ):
        ultima[str(sesion["task"])] = sid
    runs = ultimos_runs(store, list(ultima.values()))
    esperando = esperando_del_store(store)
    presencia: atascos.Presencia | None = None
    out: list[Devolucion] = []
    for tid, sid in sorted(ultima.items()):
        if not terminado(runs.get(sid), ahora):
            continue
        espera = esperando.get(tid)
        if espera is not None and espera.session == sid:
            # Solo cuenta su última sesión de trabajo: una pregunta de otra conversación, no.
            with contextlib.suppress(VersionConflict):  # la siguiente pasada lo reintenta
                r.al_esperar(store, tid, iso(ahora))
            continue
        doc = store.get("tasks", tid)
        previo = doc["data"] if doc else {}
        lane = previo.get("lane")
        if doc is None or estado(previo) != "running" or not isinstance(lane, dict):
            continue
        # El lane sigue siendo de ese run: su sesión, o sin sesión apuntada pero con la nota.
        propio = lane.get("session") == sid or (
            not lane.get("session") and lane.get("note") == t.nota
        )
        if lane.get("entregada") or not propio or por_revisar(previo) or r.retenida(tid):
            continue
        presencia = presencia or atascos.Presencia(store)
        if presencia.ocupada({**previo, "id": tid}):  # otra conversación sigue en ella
            continue
        scope = str(previo.get("scope"))
        at = iso(ahora)
        try:
            timeline = anadir(previo.get("timeline"), entrada(at, "frontier", t.por))
        except (KeyError, TypeError, ValueError):
            log.exception("%s: timeline ilegible", tid)
            out.append(Devolucion(scope, tid, "timeline ilegible"))
            continue
        cambios = {
            "status": "frontier",
            "lane": {DELETE: True},
            "timeline": timeline,
            "updatedAt": at,
            "lastAction": {"at": at, "by": t.por, "summary": i18n.t(t.sin_entrega)},
        }
        try:
            escribir(store, tid, cambios, doc["version"], at, reglas=r)
        except VersionConflict:
            out.append(Devolucion(scope, tid, i18n.t("conflicto de versión al devolver")))
            continue
        out.append(Devolucion(scope, tid))
    return out


# --- cortar un run: soltar la tarea sin cerrar ---------------------------------------------------


def cortable(task: Mapping[str, Any] | None, sid: str, reglas: Reglas | None = None) -> bool:
    """La tarea sigue en `running`, sin entregar y con el `lane` del run de `sid`: su sesión, la
    sesión de la app que lo escribió (`bandejaSession`) o, sin sesión, la nota del ciclo."""
    lane = (task or {}).get("lane")
    if task is None or estado(task) != "running" or not isinstance(lane, dict):
        return False
    nota = (reglas or Reglas()).textos.nota
    return not lane.get("entregada") and bool(
        lane.get("session") == sid
        or lane.get("bandejaSession") == sid
        or (not lane.get("session") and lane.get("note") == nota)
    )


def _entrega_parcial(
    previo: Mapping[str, Any],
    sid: str,
    motivo: str,
    at: str,
    evidencia: list[str],
    t: Textos,
) -> dict[str, Any]:
    """El parcial que deja el corte: el run no pudo escribir el suyo, así que se escribe con lo
    que se sabe, sin inventar lo hecho."""
    return {
        "at": at,
        "by": t.por,
        "verdict": "parcial",
        "done": [i18n.t(t.parcial_hecho).format(motivo=motivo, sid=sid)],
        "notDone": [i18n.t(t.parcial_falta).format(motivo=motivo, sid=sid)],
        "check": {
            "oracle": str(previo.get("oracle") or ""),
            "result": "no-pasa",
            "ownOracle": False,
            "how": i18n.t(t.parcial_como),
            "evidence": evidencia,
        },
    }


def soltar_con_parcial(
    store: Store,
    tid: str,
    sid: str,
    ahora: datetime,
    motivo: str,
    evidencia: list[str],
    *,
    reglas: Reglas | None = None,
    mas: Mapping[str, Any] | None = None,
    version: int | None = None,
) -> bool:
    """Devuelve a `frontier`, sin `lane` y con un entregable parcial, la tarea del run de `sid`.
    Solo si es `cortable`; con `version` decide quien llama, y solo se escribe si sigue siendo la
    que leyó. False si no se escribió. `mas` son campos que se escriben a la vez. No para el
    proceso: eso es de quien llama (`runner.stop`), antes."""
    r = reglas or Reglas()
    t = r.textos
    doc = store.get("tasks", tid)
    previo = doc["data"] if doc else {}
    if doc is None:
        return False
    if not (cortable(previo, sid, r) if version is None else doc["version"] == version):
        return False
    at = iso(ahora)
    try:
        timeline = anadir(previo.get("timeline"), entrada(at, "frontier", t.por))
    except (KeyError, TypeError, ValueError):
        log.exception("%s: timeline ilegible", tid)
        return False
    cambios: dict[str, Any] = {
        "status": "frontier",
        "lane": {DELETE: True},
        "timeline": timeline,
        "deliverable": _entrega_parcial(previo, sid, motivo, at, evidencia, t),
        "updatedAt": at,
        "lastAction": {"at": at, "by": t.por, "summary": i18n.t(t.cortado).format(motivo=motivo)},
        **(mas or {}),
    }
    if isinstance(previo.get("deliverable"), dict):  # el anterior no se pierde
        antes = [x for x in previo.get("deliverableLog") or [] if isinstance(x, dict)]
        cambios["deliverableLog"] = [*antes, previo["deliverable"]][-LOG_ENTREGAS:]
    try:
        escribir(store, tid, cambios, doc["version"], at, reglas=r)
    except VersionConflict:
        return False
    return True


def devolver_huerfanas(
    store: Store, ahora: datetime, arranque: datetime, *, reglas: Reglas | None = None
) -> list[Devolucion]:
    """Tareas en `running` cuyo `lane` lleva la sesión de la app que lo escribió
    (`lane.bandejaSession`) y esa sesión se cortó sin que nadie la reanudara: vuelven a
    `frontier` con un parcial, sin esperar las 24 h del latido. Así una sesión que muere con la
    tarea a medias (se cerró con un subagente o un comando de fondo vivo, falló la API, se apagó
    el equipo) no la deja parada un día entero.

    No toca: las sesiones automáticas (`devolver_sin_entrega`), lo que ya entregó, una sesión con
    un run en cola o en marcha, una que espera la respuesta del usuario ni lo que él paró."""
    from bandeja import atascos  # tardío: atascos importa este módulo

    r = reglas or Reglas()
    presencia: atascos.Presencia | None = None
    out: list[Devolucion] = []
    de_trabajo = sesiones_de_trabajo(store)
    for doc in store.query("tasks", [("status", "==", "running")]):
        tid = doc["id"]
        previo = doc["data"]
        lane = previo.get("lane")
        if not isinstance(lane, dict):
            continue
        sid = lane.get("bandejaSession")
        if not isinstance(sid, str) or not sid or sid in de_trabajo or lane.get("entregada"):
            continue
        if por_revisar(previo) or r.retenida(tid):
            continue
        if r.es_servicio(previo):
            continue
        sesion = store.get("sessions", sid)
        run = ultimos_runs(store, [sid]).get(sid)
        if sesion is not None:
            # La conversación espera al usuario aunque no tenga `task` (la de un subagente)
            pend = sesion["data"].get("preguntaPendiente")
            run_pend = (
                store.get("runs", str(pend.get("run") or "")) if isinstance(pend, dict) else None
            )
            if not (isinstance(pend, dict) and pend.get("enTexto")) and pregunta_viva(
                sesion["data"], run_pend["data"] if run_pend else None
            ):
                continue
        if run is None or not sesion_cortada(run, ahora, arranque):
            continue
        presencia = presencia or atascos.Presencia(store)
        if presencia.ocupada({**previo, "id": tid}):  # otra conversación sigue en ella
            continue
        evidencia = [
            i18n.t("último run de la sesión {0}: {1}, fin {2}").format(
                sid, run.get("status"), run.get("endedAt")
            )
        ]
        motivo = i18n.t(r.textos.huerfana)
        if soltar_con_parcial(store, tid, sid, ahora, motivo, evidencia, reglas=r):
            out.append(Devolucion(str(previo.get("scope")), tid))
    return out
