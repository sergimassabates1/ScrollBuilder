"""Que habiendo sitio no quede nada parado sin motivo, por código y sin modelo (SB-917).

Lo que el lanzador hace en cada pasada además de arrancar tareas:

- un commit que espera revisión en la cola y que nadie está revisando se lleva su tarea de
  revisión (una por commit, `REV-<sha>`), que se cierra sola cuando la cola tiene respuesta;
- una tarea que esperaba a una cancelada, o a una revisión que ya contestó, se suelta;
- si queda sitio y lo que frena es el foco que puso la persona, se le avisa en el Feed.

Ninguno se salta el foco, un veto o una pausa: solo crean o sueltan tareas, que el lanzador mira
como cualquier otra. Además, `objetivo_al_crear` da a una tarea nueva el objetivo de su madre.

Lo ya entregado y lo ya integrado son de `bandeja.integradas` y `bandeja.revision`.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import datetime, timedelta
from typing import Any

from bandeja import ciclo, cola, directivas, i18n, revision
from bandeja.config import Config
from bandeja.linea import anadir, entrada, iso
from bandeja.store import Store, VersionConflict
from bandeja.tareas import (
    bloquea_a_otras,
    es_ia,
    espera_al_usuario,
    estado,
    instante_o_none,
)

POR = "planificador"
ESPERA_REVISOR = timedelta(minutes=10)  # para que quien lo pidió busque el suyo
CERRADAS = ("done", "cancelled")
PERSISTE = timedelta(minutes=15)
ENTRE_AVISOS = timedelta(hours=24)
_AVISO = ("automaticas", "sitio")


def id_de_revision(sha: str) -> str:
    return f"REV-{sha[:8]}"


def revision_abierta(store: Store, sha: str) -> bool:
    """¿Hay una tarea de revisión sin cerrar que hable de este commit?"""
    for d in store.list("tasks"):
        t = d["data"]
        if t.get("kind") != "review" or estado(t) in (*CERRADAS, "failed"):
            continue
        if any(sha[:7] in str(t.get(k) or "") for k in ("title", "desc", "oracle")):
            return True
    return False


def _objetivo_de_la_madre(task: Mapping[str, Any], tasks: Mapping[str, Any]) -> str:
    """El de la tarea de la que cuelga o salió, subiendo hasta encontrar uno."""
    vistas: set[str] = set()
    madre = str(task.get("epic") or task.get("from") or "")
    while madre and madre not in vistas:
        vistas.add(madre)
        t = tasks.get(madre) or {}
        if isinstance(g := t.get("goal"), str) and g:
            return g
        madre = str(t.get("epic") or t.get("from") or "")
    return ""


def objetivo_al_crear(store: Store, writes: list[Any]) -> list[str]:
    """A una tarea nueva de la IA sin objetivo, en un proyecto con foco, le pone el de su madre
    (cambia la escritura). Devuelve un aviso por cada una que se queda sin él."""
    nuevas = {
        str(w.get("doc_id")): w["data"]
        for w in writes
        if isinstance(w, dict)
        and w.get("collection") == "tasks"
        and w.get("op") == "set"
        and isinstance(w.get("data"), dict)
        and es_ia(w["data"])
        and not w["data"].get("goal")
        and estado(w["data"]) not in CERRADAS
        and store.get("tasks", str(w.get("doc_id"))) is None
    }
    if not nuevas:
        return []
    ordenes, _ = directivas.leer_con_ilegibles(store)
    vista = directivas.vista(ordenes, {}, {})
    tasks = {d["id"]: d["data"] for d in store.list("tasks")}
    tasks.update(
        {
            str(w.get("doc_id")): w["data"]
            for w in writes
            if isinstance(w, dict) and w.get("op") == "set" and isinstance(w.get("data"), dict)
        }
    )
    avisos = []
    for tid, datos in nuevas.items():
        foco = vista.foco(str(datos.get("scope") or ""))
        if not foco:
            continue
        if goal := _objetivo_de_la_madre(datos, tasks):
            datos["goal"] = goal
            continue
        avisos.append(
            i18n.t(
                "{0}: su proyecto está centrado en {1} y no tiene objetivo, así que no arrancará "
                "sola. Ponle en `goal` el objetivo al que sirve."
            ).format(tid, ", ".join(sorted(foco)))
        )
    return avisos


# --- revisar lo que espera en la cola -----------------------------------------------------------


def _cubierto(
    store: Store, cambio: cola.SinRevisar, sesiones: list[dict[str, Any]], ahora: datetime
) -> bool:
    """¿Alguien lo está revisando o lo va a revisar sin ayuda?"""
    if revision_abierta(store, cambio.sha):
        return True
    doc = store.get("tasks", cambio.tarea) if cambio.tarea else None
    if doc is None:
        return False
    # La que lanzó el lanzador la entrega sola `bandeja.integradas`, y se revisa la entrega
    if any(s["id"] == cambio.autor and s.get("launcher") for s in sesiones):
        # Aquí y no arriba: `integradas` importa este módulo
        from bandeja import integradas

        turno = cola.Turno(cambio.sha, cambio.at)
        task = {**doc["data"], "id": cambio.tarea}
        entregable = integradas.por_entregar(task, turno)
        if entregable and not integradas.aplazada(store, task, ahora):
            return True
    suyas = [s for s in sesiones if s.get("review") == cambio.tarea and not s.get("cortada")]
    ultimos = ciclo.ultimos_runs(store, [s["id"] for s in suyas])
    if any(r.get("status") in ciclo.VIVOS for r in ultimos.values()):
        return True
    if revision.entregada_en(doc["data"]) is None:
        return False
    # Entregada: su revisión sale sola, salvo que ya la tuviera y no contestara a la cola
    pedido = instante_o_none(cambio.at)
    return not any(
        pedido and (c := instante_o_none(s.get("createdAt"))) and c >= pedido for s in suyas
    )


def _tarea_de_revision(store: Store, cambio: cola.SinRevisar, at: str) -> dict[str, Any]:
    tasks = {d["id"]: d["data"] for d in store.list("tasks")}
    suya = tasks.get(cambio.tarea) or {}
    goal = suya.get("goal") or _objetivo_de_la_madre(suya, tasks)
    if not goal:  # sin origen con objetivo: publicar lo pedido es del foco
        ordenes, _ = directivas.leer_con_ilegibles(store)
        goal = min(directivas.vista(ordenes, {}, {}).foco(cambio.pid), default="")
    desc = i18n.t(
        "Revisión independiente del commit {0} («{1}»), que espera en la cola de publicación. "
        "Lee su diff contra origin/main (si no tienes el commit: `git fetch {2} refs/cola/{0}`) "
        "y pasa sus tests. Contesta con la herramienta `cola`, acción `revisar`, con ese sha "
        "completo y, si lo devuelves, qué falta. No cambies el código. Al contestar, esta tarea "
        "se cierra sola."
    ).format(cambio.sha, cambio.titulo, cambio.entrada)
    return {
        "scope": cambio.pid,
        "owner": revision.revisor(cambio.pid, {}),
        "kind": "review",
        "area": "tech",
        "status": "frontier",
        "priority": 1,
        "title": i18n.t("Revisar: {0}").format(cambio.titulo),
        "desc": desc,
        "oracle": i18n.t("La cola tiene respuesta para el commit {0}.").format(cambio.sha[:8]),
        "revisaCommit": {"pid": cambio.pid, "sha": cambio.sha},
        **({"goal": goal} if goal else {}),
        **({"from": cambio.tarea} if cambio.tarea else {}),
        "source": "ia:planificador",
        "blockedBy": [],
        "createdAt": at,
        "updatedAt": at,
        "timeline": [entrada(at, "frontier", POR)],
        "lastAction": {"at": at, "by": POR, "summary": i18n.t("Creada sola: falta revisarlo")},
    }


def _cerrar_revision(
    store: Store, doc: Mapping[str, Any], contestado: bool, ahora: datetime
) -> None:
    task, at = doc["data"], iso(ahora)
    nuevo = "done" if contestado else "cancelled"
    resumen = (
        i18n.t("La cola ya tiene respuesta")
        if contestado
        else i18n.t("Ese commit ya no espera revisión")
    )
    cambios: dict[str, Any] = {
        "status": nuevo,
        "timeline": anadir(task.get("timeline"), entrada(at, nuevo, POR)),
        "updatedAt": at,
        "lastAction": {"at": at, "by": POR, "summary": resumen},
    }
    if contestado:
        cambios["doneAt"] = at
        cambios["doneOn"] = ahora.astimezone().date().isoformat()
    store.update("tasks", doc["id"], cambios, doc["version"])


def revisiones_de_la_cola(
    cfg: Config, store: Store, activos: Collection[str], ahora: datetime
) -> bool:
    """Crea las tareas de revisión que faltan y cierra las contestadas; True si escribió."""
    if not (cola.carpeta_cola(cfg) / "cola.db").is_file():
        return False
    c = cola.Cola(cfg, store)
    hecho = False
    propias = [
        d
        for d in store.list("tasks")
        if isinstance(d["data"].get("revisaCommit"), dict) and estado(d["data"]) not in CERRADAS
    ]
    pendientes = c.sin_revisar()
    esperan = {(p.pid, p.sha) for p in pendientes}
    sesiones = [{**d["data"], "id": d["id"]} for d in store.list("sessions")]
    for doc in propias:
        que = doc["data"]["revisaCommit"]
        clave = (str(que.get("pid")), str(que.get("sha")))
        suyas = [s["id"] for s in sesiones if doc["id"] in (s.get("task"), s.get("review"))]
        runs = ciclo.ultimos_runs(store, suyas).values()
        if clave in esperan or any(r.get("status") in ciclo.VIVOS for r in runs):
            continue
        try:
            _cerrar_revision(store, doc, c.contestado(*clave), ahora)
            hecho = True
        except VersionConflict:
            continue
    for cambio in pendientes:
        pedido = instante_o_none(cambio.at)
        tid = id_de_revision(cambio.sha)
        if (
            cambio.pid not in activos
            or (pedido and ahora - pedido < ESPERA_REVISOR)
            or store.get("tasks", tid) is not None  # una por commit, pase lo que pase
            or _cubierto(store, cambio, sesiones, ahora)
        ):
            continue
        try:
            store.set("tasks", tid, _tarea_de_revision(store, cambio, iso(ahora)), None)
            hecho = True
        except VersionConflict:
            continue
    return hecho


# --- soltar lo que ya no espera -----------------------------------------------------------------


def _ya_no_llegara(tid: str, otra: Mapping[str, Any]) -> bool:
    """Cancelada (salvo que la persona eligiera dejarla bloqueando) o una revisión que ya
    contestó, aunque falte cerrarla."""
    if estado(otra) == "cancelled":
        dep = (otra.get("cancelada") or {}).get("dependientes") or {}
        return not (dep.get("accion") == "mantener" and tid in (dep.get("ids") or []))
    return otra.get("kind") == "review" and revision.entregada_en(otra) is not None


def soltar(store: Store, activos: Collection[str], ahora: datetime) -> bool:
    docs = store.list("tasks")
    tasks = {d["id"]: d["data"] for d in docs}
    hecho = False
    for doc in docs:
        tid, task = doc["id"], doc["data"]
        bloqueos = task.get("blockedBy")
        if (
            task.get("scope") not in activos
            or not isinstance(bloqueos, list)
            or not bloqueos
            or estado(task) not in ("pending", "frontier")
            or not es_ia(task)
            or espera_al_usuario(task)
        ):
            continue
        frenan = [
            b
            for b in bloqueos
            if estado(tasks.get(b, {})) != "done" and bloquea_a_otras(tasks.get(b))
        ]
        fuera = [b for b in frenan if b in tasks and _ya_no_llegara(tid, tasks[b])]
        libre = estado(task) == "pending" and len(fuera) == len(frenan)
        if not fuera and not libre:
            continue
        at = iso(ahora)
        cambios: dict[str, Any] = {
            "updatedAt": at,
            "lastAction": {"at": at, "by": POR, "summary": i18n.t("Ya no espera a nada: suelta")},
        }
        if fuera:
            cambios["blockedBy"] = [b for b in bloqueos if b not in fuera]
        if libre:
            cambios["status"] = "frontier"
            cambios["timeline"] = anadir(task.get("timeline"), entrada(at, "frontier", POR))
        try:
            store.update("tasks", tid, cambios, doc["version"])
            hecho = True
        except VersionConflict:
            continue
    return hecho


# --- avisar de que hay sitio y depende de la persona --------------------------------------------


def avisar(store: Store, fuera_de_foco: list[str], ahora: datetime) -> None:
    """`fuera_de_foco`: lo único que se podría arrancar en el sitio libre si la persona cambiara
    el foco. Un recordatorio, si dura, y no otro mientras siga abierto ni antes de un día."""
    doc = store.get(*_AVISO)
    datos = dict(doc["data"]) if doc else {}
    antes = dict(datos)
    if not fuera_de_foco:
        datos.pop("desde", None)
    else:
        datos.setdefault("desde", iso(ahora))
        desde, ultimo = instante_o_none(datos["desde"]), instante_o_none(datos.get("at"))
        previo = store.get("tasks", str(datos.get("aviso") or "-"))
        if (
            desde
            and ahora - desde >= PERSISTE
            and (ultimo is None or ahora - ultimo >= ENTRE_AVISOS)
            and (previo is None or estado(previo["data"]) in CERRADAS)
        ):
            # Aquí y no arriba: `recordatorios` acaba importando el lanzador, que importa esto
            from bandeja import recordatorios

            cuando = (ahora - timedelta(minutes=1)).astimezone().strftime("%Y-%m-%dT%H:%M")
            tid, nuevo = recordatorios.nuevo(
                store,
                titulo=i18n.t("Hay sitio libre y lo que queda está fuera de tu foco"),
                cuando=cuando,
                detalle=i18n.t(
                    "No arranco nada más porque el foco que pusiste no lo incluye: {0}. Si quieres "
                    "que avance, cambia el foco en «En directo»; si no, no hagas nada."
                ).format(", ".join(fuera_de_foco[:10])),
                ahora=ahora,
            )
            store.set("tasks", tid, nuevo, None)
            datos.update(aviso=tid, at=iso(ahora))
    if datos != antes:
        store.set(*_AVISO, datos, doc["version"] if doc else None)
