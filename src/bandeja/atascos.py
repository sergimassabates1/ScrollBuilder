"""Tareas paradas: cuándo lo está una, por qué (en una frase) y qué la desatasca.

Las reglas de arriba son puras (solo leen) y sirven a cualquier triaje; `lista` es lo que enseña
«En directo» y `desatascar`, lo que hace su botón. Nada de esto gasta: no hay modelo.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from bandeja import ciclo, i18n
from bandeja.esperas import esperando_del_store, pregunta_viva
from bandeja.linea import anadir, entrada, iso
from bandeja.store import DELETE, Store, VersionConflict
from bandeja.tareas import (
    Tablero,
    _actividad_viva,
    _hijas,
    bloquea_a_otras,
    es_ia,
    es_recordatorio,
    espera_al_usuario,
    estado,
    instante_o_none,
)

CERRADAS = ("done", "cancelled")
GRACIA_RESPUESTA = timedelta(minutes=30)  # lo que tarda quien responde en mover la tarea
RECIENTE = timedelta(hours=2)  # con su conversación a la vista y ya parada
A_CIEGAS = timedelta(hours=24)  # una sesión de fuera: no se ve si sigue


# --- las reglas ----------------------------------------------------------------------------------


def es_servicio(task: Mapping[str, Any] | None) -> bool:
    """Tarea fija de un servicio permanente (etiqueta «servicio»): no tiene principio y fin."""
    labels = (task or {}).get("labels")
    return isinstance(labels, list) and "servicio" in labels


def epica_en_curso(task: Mapping[str, Any], t: Tablero) -> bool:
    """Epic con alguna hija sin acabar: su trabajo está en las hijas."""
    return task.get("kind") == "plan-epic" and any(
        estado(t.tasks[h]) not in CERRADAS for h in _hijas(task, t)
    )


def sin_nadie(
    task: Mapping[str, Any], t: Tablero, ahora: datetime, margen: timedelta | None = None
) -> bool:
    """En marcha, sin lane vivo ni actividad en `margen` (24 h de serie)."""
    return (
        estado(task) == "running"
        and not epica_en_curso(task, t)
        and not _actividad_viva(task, ahora, margen)
    )


def _alcanza(tasks: Mapping[str, dict[str, Any]], origen: str, destino: str) -> bool:
    """Se llega de `origen` a `destino` siguiendo `blockedBy`."""
    visto: set[str] = set()
    pendientes = [origen]
    while pendientes:
        actual = pendientes.pop()
        if actual == destino:
            return True
        if actual in visto:
            continue
        visto.add(actual)
        pendientes.extend(tasks.get(actual, {}).get("blockedBy") or [])
    return False


def bloqueos_rotos(task: dict[str, Any], t: Tablero) -> tuple[list[str], list[str]]:
    """De su `blockedBy`: (los que ya no llegarán: no existen, fallaron, se cancelaron o forman un
    ciclo; los recordatorios, que nunca bloquean a la IA). Una cancelada que la persona eligió
    dejar bloqueando no cuenta."""
    if estado(task) == "blocked-question":
        return [], []
    id_ = task.get("id")
    rotos: set[str] = set()
    recordatorios: set[str] = set()
    for b in task.get("blockedBy") or []:
        bloqueante = t.tasks.get(b)
        if es_recordatorio(bloqueante):
            recordatorios.add(b)
            continue
        roto = bloqueante is None or estado(bloqueante) == "failed"
        if bloqueante is not None and estado(bloqueante) == "cancelled":
            dep = (bloqueante.get("cancelada") or {}).get("dependientes") or {}
            roto = not (dep.get("accion") == "mantener" and id_ in (dep.get("ids") or []))
        if roto or (id_ and _alcanza(t.tasks, b, id_)):
            rotos.add(b)
    return sorted(rotos), sorted(recordatorios)


def epica_cerrada(task: dict[str, Any], t: Tablero) -> tuple[list[str], int] | None:
    """Si todas las hijas de una epic están cerradas: (las hijas, cuántas quedaron hechas)."""
    if task.get("kind") != "plan-epic":
        return None
    hijas = sorted(i for i, h in t.tasks.items() if h.get("epic") == task.get("id"))
    if not hijas or any(estado(t.tasks[h]) not in CERRADAS for h in hijas):
        return None
    return hijas, sum(1 for h in hijas if estado(t.tasks[h]) == "done")


def respondida_desde(
    task: dict[str, Any], t: Tablero, ahora: datetime, gracia: timedelta = GRACIA_RESPUESTA
) -> datetime | None:
    """Desde cuándo una pregunta ya respondida sigue con la tarea en `blocked-question`; None si
    no es el caso, si hay otra pregunta abierta o si aún está dentro de la gracia."""
    pregunta = task.get("question")
    if estado(task) != "blocked-question" or not isinstance(pregunta, dict):
        return None
    id_ = str(task.get("id"))
    if not pregunta.get("answer") or id_ in t.esperando:
        return None
    vence = instante_o_none(t.visuales_abiertos.get(id_))
    if vence and vence > ahora:
        return None
    desde = (
        instante_o_none(pregunta.get("answeredAt"))
        or instante_o_none((task.get("lastAction") or {}).get("at"))
        or instante_o_none(task.get("updatedAt"))
    )
    return desde if desde is not None and ahora - desde > gracia else None


def margen(store: Store, lane: Mapping[str, Any]) -> timedelta | None:
    """Cuánto sin señales basta para darla por parada, según su conversación. None = no se toca:
    alguna sigue viva, pregunta algo a la persona o la paró ella."""
    from bandeja import directo  # tardío: directo acaba importando las tareas automáticas

    ids = [str(x) for x in (lane.get("bandejaSession"), lane.get("session")) if x]
    runs = ciclo.ultimos_runs(store, ids)
    vivas = {str(run.get("session")) for run, _, _ in directo.runs_vivos(store)}
    vista = False
    for sid in ids:
        run, doc = runs.get(sid), store.get("sessions", sid)
        if sid in vivas or (run or {}).get("status") == "stopped":
            return None
        if doc is None:
            continue
        pend = doc["data"].get("preguntaPendiente")
        de = store.get("runs", str(pend.get("run") or "")) if isinstance(pend, dict) else None
        if pregunta_viva(doc["data"], de["data"] if de else None):
            return None
        vista = vista or run is not None
    return RECIENTE if vista else A_CIEGAS


# --- ¿hay alguien detrás? ------------------------------------------------------------------------

VIVO = "vivo"  # alguien está en ello o se le espera
RECIENTE_AUN = "reciente"  # hay señales recientes: puede que sí
PARADO = "parado"  # la persona paró su conversación
NADIE = "nadie"


class Presencia:
    """La única respuesta a «¿hay alguien detrás de esta tarea?»: la usan la lista, su botón y la
    retomada automática. Mira sus conversaciones (las apunte o no el `lane`) y, ante la duda, dice
    que hay alguien."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.sesiones: dict[str, dict[str, Any]] = {}
        self.de_tarea: dict[str, list[str]] = {}
        for d in store.list("sessions"):
            self.sesiones[d["id"]] = d["data"]
            for campo in ("task", "review"):
                if isinstance(tid := d["data"].get(campo), str):
                    self.de_tarea.setdefault(tid, []).append(d["id"])

    def de(self, task: Mapping[str, Any], t: Tablero, ahora: datetime) -> str:
        """`VIVO`, `PARADO`, `RECIENTE_AUN` o `NADIE`."""
        tid = str(task.get("id"))
        if tid in t.esperando or epica_en_curso(task, t):
            return VIVO
        lane = task.get("lane")
        lane = lane if isinstance(lane, dict) else {}
        del_lane = [str(x) for k in ("session", "bandejaSession") if (x := lane.get(k))]
        ids = list(dict.fromkeys([*self.de_tarea.get(tid, []), *del_lane]))
        runs = [d["data"] for d in self.store.list_in("runs", "session", ids, sin=("steps",))]
        if any(r.get("status") in ciclo.VIVOS for r in runs):
            return VIVO
        for sid in ids:
            doc = self.sesiones.get(sid) or {}
            pend = doc.get("preguntaPendiente")
            if isinstance(pend, dict):
                run = self.store.get("runs", str(pend.get("run") or ""))
                if pregunta_viva(doc, run["data"] if run else None):
                    return VIVO
        ultimos = ciclo.ultimos_runs(self.store, ids)
        if any(r.get("status") == "stopped" for r in ultimos.values()):
            return PARADO
        # Con la conversación de quien la tiene a la vista se sabe que no sigue: bastan 2 h; a
        # ciegas, 24. Un chat anterior de la tarea no dice nada de quien la tiene ahora.
        plazo = RECIENTE if any(r.get("session") in del_lane for r in runs) else A_CIEGAS
        fines = [x for r in runs if (x := instante_o_none(r.get("endedAt")))]
        if _actividad_viva(task, ahora, plazo) or any(ahora - x < plazo for x in fines):
            return RECIENTE_AUN
        return NADIE


# --- devolver a la cola ---------------------------------------------------------------------------

# La nota de la vez anterior (`de_vuelta`, con su fecha): solo se guarda la última. Un «↻» de la
# persona no se toca.
MARCA = re.compile(r"(?:\A|\n\n)↻ [^\n]*\(\d{4}-\d\d-\d\d\)[^\n]*")


def _donde_estaba(task: Mapping[str, Any]) -> str:
    """Quién la tenía y dónde quedó el trabajo, con lo que haya apuntado."""
    lane = task.get("lane")
    lane = lane if isinstance(lane, dict) else {}
    git = task.get("git")
    prs = git.get("prs") if isinstance(git, dict) else None
    pistas = [lane.get("by"), lane.get("where"), lane.get("note")]
    pistas += [
        i18n.t("conversación {0}").format(x)
        for x in dict.fromkeys([lane.get("session"), lane.get("bandejaSession")])
        if x
    ]
    pistas += [p.get("head") for p in prs or [] if isinstance(p, dict)]
    return " · ".join(t for x in dict.fromkeys(pistas) if (t := " ".join(str(x or "").split())))


def de_vuelta(
    task: Mapping[str, Any], at: str, por: str, resumen: str, destino: str = "frontier"
) -> dict[str, Any]:
    """Los cambios que devuelven una tarea a la cola sin perder dónde estaba: el `lane` se quita
    y lo que decía queda escrito en la descripción."""
    cambios: dict[str, Any] = {
        "status": destino,
        "lane": {DELETE: True},
        "timeline": anadir(task.get("timeline"), entrada(at, destino, por)),
        "updatedAt": at,
        "lastAction": {"at": at, "by": por, "summary": resumen},
    }
    if donde := _donde_estaba(task):
        nota = i18n.t(
            "↻ Devuelta a la cola ({0}). Continúa lo que hay, no empieces de cero, y no borres "
            "cambios sin guardar. Estaba en: {1}."
        ).format(at[:10], donde)
        previa = MARCA.sub("", str(task.get("desc") or ""))
        cambios["desc"] = f"{previa}\n\n{nota}".strip()
    return cambios


# --- lo que enseña «En directo» ------------------------------------------------------------------


@dataclass
class _Foto:
    tasks: dict[str, dict[str, Any]] = field(default_factory=dict)
    versiones: dict[str, int] = field(default_factory=dict)
    esperando: Collection[str] = ()
    visuales_abiertos: Mapping[str, str] = field(default_factory=dict)
    pausadas: Collection[str] = ()


def _foto(store: Store) -> _Foto:
    foto = _Foto(
        esperando=esperando_del_store(store),
        pausadas={d["id"] for d in store.list("pausas")},
    )
    for d in store.list("tasks"):
        foto.tasks[d["id"]] = {**d["data"], "id": d["id"]}
        foto.versiones[d["id"]] = d["version"]
    return foto


def _quieta_a_proposito(task: Mapping[str, Any], foto: _Foto) -> bool:
    """De la persona, aparcada, pausada o esperándola: no está atascada."""
    id_ = str(task.get("id"))
    return (
        not es_ia(task)
        or es_servicio(task)
        or task.get("later") is True
        or id_ in foto.pausadas
        or id_ in foto.esperando
        or espera_al_usuario(task)
    )


def _de_sin_proceso(
    task: dict[str, Any], foto: _Foto, hay: str, minutos: int | None
) -> dict[str, Any] | None:
    """`porque` y `accion` de una tarea en marcha sin proceso; None si no está parada."""
    if hay == VIVO and not espera_al_usuario(task) and str(task.get("id")) not in foto.esperando:
        return None
    horas = None if minutos is None else max(1, round(minutos / 60))
    dias = horas // 24 if horas and horas >= 48 else None
    lane = task.get("lane")
    accion = None
    if cerrada := epica_cerrada(task, foto):
        porque = _frase_de_epica(cerrada[1])
    elif isinstance(lane, dict) and lane.get("entregada"):
        porque = i18n.t("Entregada y sin revisar.")
    elif espera_al_usuario(task) or str(task.get("id")) in foto.esperando:
        porque = i18n.t("Espera tu respuesta.")
    elif str(task.get("id")) in foto.pausadas:
        porque = i18n.t("En pausa.")
    elif task.get("later") is True:
        porque = i18n.t("Aparcada.")
    elif hay == RECIENTE_AUN:
        porque = (
            i18n.t("Puede que nadie la esté trabajando.")
            if horas is None
            else i18n.t("Sin señales desde hace {0} h: puede que nadie la esté trabajando.").format(
                horas
            )
        )
    else:
        if hay == PARADO:
            porque = i18n.t("Paraste su conversación.")
        elif horas is None:
            porque = i18n.t("Nadie la está trabajando.")
        elif dias:
            porque = i18n.t("Nadie la está trabajando: sin señales desde hace {0} días.").format(
                dias
            )
        else:
            porque = i18n.t("Nadie la está trabajando: sin señales desde hace {0} h.").format(horas)
        if not es_servicio(task):
            accion = "retomar"
    return {"porque": porque, "accion": accion, "version": foto.versiones.get(str(task.get("id")))}


def _frase_de_epica(hechas: int) -> str:
    if hechas:
        return i18n.t("Sus tareas ya están cerradas: falta cerrarla.")
    return i18n.t("Todas sus tareas están canceladas.")


def _atasco(task: dict[str, Any], foto: _Foto, ahora: datetime) -> tuple[str, str | None] | None:
    """(la frase, la acción) de una tarea parada que no está en marcha; None si no lo está."""
    st = estado(task)
    if st in CERRADAS or _quieta_a_proposito(task, foto):
        return None
    if cerrada := epica_cerrada(task, foto):
        return _frase_de_epica(cerrada[1]), None
    if st == "running":
        return None  # sin nadie detrás ya va en «sin proceso»
    if st == "failed":
        return i18n.t("Falló y nadie la ha vuelto a coger."), "reintentar"
    rotos, recordatorios = bloqueos_rotos(task, foto)
    if rotos or recordatorios:
        nombres = ", ".join(
            f"«{(foto.tasks.get(x) or {}).get('title') or x}»" for x in rotos or recordatorios
        )
        return i18n.t("Espera a algo que ya no va a llegar: {0}.").format(nombres), "desbloquear"
    if respondida_desde(task, foto, ahora):
        if (task.get("question") or {}).get("to") == "yo":
            return i18n.t("Ya respondiste a su pregunta y sigue parada."), "seguir"
        return i18n.t("Su pregunta ya está respondida y sigue parada."), "seguir"
    return None


def _filas_sin_proceso(
    foto: _Foto, presencia: Presencia, ahora: datetime, sin_proceso: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    filas = []
    for x in sin_proceso:
        task = foto.tasks[x["id"]]
        hay = presencia.de(task, foto, ahora)
        if fila := _de_sin_proceso(task, foto, hay, x["minutos"]):
            filas.append({**x, **fila})
    return filas


def ids_sin_proceso(store: Store, ahora: datetime, sin_proceso: list[dict[str, Any]]) -> set[str]:
    """Las de `sin_proceso` que salen en la lista: toda cifra «sin proceso» cuenta estas."""
    filas = _filas_sin_proceso(_foto(store), Presencia(store), ahora, sin_proceso)
    return {x["id"] for x in filas}


def lista(store: Store, ahora: datetime, sin_proceso: list[dict[str, Any]]) -> dict[str, Any]:
    """`sinProceso` con su `porque` y su `accion` (sin las que sí tienen a alguien), y
    `atascadas`: las demás paradas."""
    foto, presencia = _foto(store), Presencia(store)
    ya = {x["id"] for x in sin_proceso}
    filas, otras = _filas_sin_proceso(foto, presencia, ahora, sin_proceso), []
    for id_, task in sorted(foto.tasks.items()):
        if id_ in ya:
            continue
        try:
            atasco = _atasco(task, foto, ahora)
            if atasco is None or presencia.de(task, foto, ahora) == VIVO:
                continue
        except (AttributeError, KeyError, TypeError, ValueError):
            continue  # una tarea mal escrita no tumba la lista
        otras.append(
            {
                "id": id_,
                "s": str(task.get("scope") or ""),
                "titulo": str(task.get("title") or id_),
                "quien": str(task.get("owner") or ""),
                "porque": atasco[0],
                "accion": atasco[1],
                "version": foto.versiones[id_],
            }
        )
    return {"sinProceso": filas, "atascadas": otras}


class NoSePuede(Exception):
    """El botón ya no vale: la tarea cambió o hay alguien con ella."""


def desatascar(store: Store, id_: str, accion: str, if_version: int, ahora: datetime) -> None:
    """Hace lo que dice el botón de la fila, si la tarea sigue parada por eso: se vuelve a mirar
    al pulsar. KeyError si no existe, NoSePuede y VersionConflict."""
    foto = _foto(store)
    task = foto.tasks.get(id_)
    if task is None:
        raise KeyError(id_)
    if foto.versiones[id_] != if_version:
        raise VersionConflict("tasks", id_, foto.versiones[id_])
    from bandeja import directo  # tardío: directo acaba importando las tareas automáticas

    quien = Presencia(store).de(task, foto, ahora)
    sin = [x for x in directo.sin_proceso(store, ahora) if x["id"] == id_]
    if sin:
        fila = _de_sin_proceso(task, foto, quien, sin[0]["minutos"])
        hay = fila["accion"] if fila else None
    else:
        hay = (_atasco(task, foto, ahora) or ("", None))[1]
    if hay != accion or quien == VIVO:
        raise NoSePuede(i18n.t("Ya no está parada."))
    at = iso(ahora)
    resumen = i18n.t("Desatascada")
    bloqueada = any(
        estado(foto.tasks.get(b, {})) != "done" and bloquea_a_otras(foto.tasks.get(b))
        for b in task.get("blockedBy") or []
    )
    if accion == "desbloquear":
        rotos, recordatorios = bloqueos_rotos(task, foto)
        fuera = {*rotos, *recordatorios}
        quedan = [b for b in task.get("blockedBy") or [] if b not in fuera]
        cambios: dict[str, Any] = {
            "blockedBy": quedan,
            "updatedAt": at,
            "lastAction": {"at": at, "by": "yo", "summary": resumen},
        }
        if estado(task) == "pending" and not quedan:
            cambios["status"] = "frontier"
            cambios["timeline"] = anadir(task.get("timeline"), entrada(at, "frontier", "yo"))
    else:  # con bloqueos aún abiertos vuelve a esperarlos, no a la cola
        cambios = de_vuelta(task, at, "yo", resumen, "pending" if bloqueada else "frontier")
    store.update("tasks", id_, cambios, if_version)
