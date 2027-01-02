"""Que habiendo sitio no quede nada parado sin motivo, por código y sin modelo (SB-917).

Lo que el lanzador hace en cada pasada además de arrancar tareas:

- un commit que espera revisión en la cola y que nadie está revisando se lleva su tarea de
  revisión (una por commit, `REV-<sha>`), que se cierra sola cuando la cola tiene respuesta;
- una tarea que esperaba a una cancelada, o a una revisión que ya contestó, se suelta;
- una tarea de la IA «pendiente» sin nada que esperar escrito se suelta: no arrancaría nunca;
- si queda sitio y lo que frena es el foco que puso la persona, se le avisa en el Feed;
- si queda sitio y cuota y un proyecto no tiene ninguna tarea lista, una conversación repone su
  cola (`reponer`): crea lo que ya se puede hacer de las paradas y de los objetivos activos.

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
from bandeja.runner import fallo_de_instalacion
from bandeja.store import Doc, Store, VersionConflict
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
SIN_MOTIVO = timedelta(hours=1)  # una pendiente que no dice a qué espera

FALTAN = timedelta(minutes=10)  # sin ninguna lista, antes de reponer
DESCANSO = timedelta(minutes=30)  # entre dos reposiciones de un proyecto, si la última dio fruto
SIN_FRUTO = timedelta(hours=6)  # si de la última no arrancó nada
NUEVAS_MAX = 10  # tareas por reposición
PARADAS_MAX = 40  # las que se le enseñan
OBJETIVOS_MAX = 20
_REPONER = ("automaticas", "reponer")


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
        "y pasa solo los tests de lo que toca: la batería completa, ruff y mypy los pasa la cola "
        "antes de publicar, no los repitas. Contesta con la herramienta `cola`, acción `revisar`, "
        "con ese sha completo y, si lo devuelves, qué falta. No cambies el código. "
        "Al contestar, esta tarea se cierra sola."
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


def _sin_motivo(task: Mapping[str, Any], ahora: datetime) -> bool:
    """Pendiente, sin decir a qué espera (ni otra tarea, ni una fecha, ni «Algún día»)."""
    tocada = instante_o_none(task.get("updatedAt"))
    return (
        estado(task) == "pending"
        and not task.get("start")
        and task.get("later") is not True
        and (tocada is None or ahora - tocada >= SIN_MOTIVO)
    )


def soltar(store: Store, activos: Collection[str], ahora: datetime) -> bool:
    docs = store.list("tasks")
    tasks = {d["id"]: d["data"] for d in docs}
    hecho = False
    for doc in docs:
        tid, task = doc["id"], doc["data"]
        bloqueos = task.get("blockedBy") or []
        if (
            task.get("scope") not in activos
            or not isinstance(bloqueos, list)
            or not all(isinstance(b, str) for b in bloqueos)
            or not (bloqueos or _sin_motivo(task, ahora))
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


# --- reponer la cola ----------------------------------------------------------------------------


def encargo(
    nombre: str, paradas: Mapping[str, str], objetivos: Mapping[str, str], cuantas: int
) -> str:
    """Lo que se le pide a la conversación que repone. `paradas`: tarea → título y motivo."""
    partes = [
        i18n.t(
            "En {0} hay sitio y cuota, y ninguna tarea lista. Deja como mucho {1} que Claude pueda "
            "empezar ya. Solo prepara la cola: no hagas el trabajo ni toques código."
        ).format(nombre, cuantas)
    ]
    if paradas:
        lista = "\n".join(f"- {t}: {x}" for t, x in list(paradas.items())[:PARADAS_MAX])
        partes.append(
            i18n.t(
                "1. Empieza por las paradas. Lee cada una: si solo una parte espera (una fecha, "
                "otra tarea, un paso de la persona) y el resto ya se puede hacer, crea una tarea "
                "con ese resto y `from` la parada. No le quites la espera a la parada.\n{0}"
            ).format(lista)
        )
    if objetivos:
        lista = "\n".join(f"- {g}: {x}" for g, x in list(objetivos.items())[:OBJETIVOS_MAX])
        partes.append(
            i18n.t(
                "2. Si aún faltan, crea las que más acerquen a los objetivos activos, con su id en "
                "`goal`:\n{0}"
            ).format(lista)
        )
    else:
        partes.append(
            i18n.t(
                "2. No hay objetivos activos. No crees tareas nuevas que no salgan de una parada."
            )
        )
    partes.append(
        i18n.t(
            "Cada tarea nueva: `status` «frontier», sin `blockedBy` ni `start`, con `owner`, "
            "`goal`, `priority`, `oracle` y un `desc` que se entienda sin esta conversación. "
            "Respeta su foco y sus vetos (`bandeja tablero list --coll directivas`). Antes busca "
            "en las abiertas y en las cerradas hace poco: nada repetido, ni documentos sobre "
            "documentos, ni nada que necesite a la persona para empezar. Si no queda nada que "
            "valga la pena, no crees nada y di por qué. Al acabar, esta tarea se cierra sola."
        )
    )
    return "\n\n".join(partes)


def _dio_fruto(tid: str, desde: datetime | None, scope: str, sesiones: list[Doc]) -> bool:
    """¿Arrancó en su proyecto algo más desde que se creó?"""
    return any(
        s["data"].get("launcher")
        and s["data"].get("scope") == scope
        and s["data"].get("task") not in (None, tid)
        and (c := instante_o_none(s["data"].get("createdAt"))) is not None
        and (desde is None or c > desde)
        for s in sesiones
    )


def cerrar_reposiciones(store: Store, ahora: datetime) -> bool:
    """Cierra las que ya han acabado: no llevan revisión ni se repiten."""
    hecho = False
    for doc in store.list("tasks"):
        task = doc["data"]
        if not task.get("repone") or estado(task) != "running":
            continue
        suyas = [s["id"] for s in store.query("sessions", [("task", "==", doc["id"])])]
        runs = list(ciclo.ultimos_runs(store, suyas).values())
        if not runs or any(r.get("status") in ciclo.VIVOS for r in runs):
            continue
        if all(fallo_de_instalacion(r) for r in runs):
            continue  # no llegó a empezar: vuelve a la cola como cualquiera
        bien = any(r.get("status") == "done" for r in runs)
        nuevo, at = ("done" if bien else "cancelled"), iso(ahora)
        cambios: dict[str, Any] = {
            "status": nuevo,
            "timeline": anadir(task.get("timeline"), entrada(at, nuevo, POR)),
            "updatedAt": at,
            "lastAction": {"at": at, "by": POR, "summary": i18n.t("Cola repuesta")}
            if bien
            else {"at": at, "by": POR, "summary": i18n.t("No se pudo reponer la cola")},
        }
        if bien:
            cambios["doneAt"] = at
            cambios["doneOn"] = ahora.astimezone().date().isoformat()
        try:
            store.update("tasks", doc["id"], cambios, doc["version"])
            hecho = True
        except VersionConflict:
            continue
    return hecho


def reponer(
    cfg: Config,
    store: Store,
    faltan: Mapping[str, Mapping[str, str]],
    hueco: int,
    ahora: datetime,
) -> bool:
    """`faltan`: los proyectos sin ninguna lista y, de cada uno, sus paradas con el motivo. Si
    dura, crea la tarea que repone su cola; una por proyecto y con descanso. True si creó."""
    doc = store.get(*_REPONER)
    antes = dict(doc["data"]) if doc else {}
    datos: dict[str, Any] = {
        s: {k: v for k, v in x.items() if k != "desde" or s in faltan}
        for s, x in antes.items()
        if isinstance(x, dict)
    }
    hecho = False
    vista: directivas.Vista | None = None
    for scope, paradas in faltan.items():
        suyo = datos.setdefault(scope, {})
        suyo.setdefault("desde", iso(ahora))
        desde, ultima = instante_o_none(suyo["desde"]), instante_o_none(suyo.get("at"))
        if desde and ahora - desde < FALTAN:
            continue
        previa = store.get("tasks", str(suyo.get("tarea") or "-"))
        if previa is not None and estado(previa["data"]) not in (*CERRADAS, "failed"):
            continue
        if ultima and ahora - ultima < SIN_FRUTO:
            fruto = _dio_fruto(str(suyo.get("tarea")), ultima, scope, store.list("sessions"))
            if not fruto or ahora - ultima < DESCANSO:
                continue
        if vista is None:
            goals = {g["id"]: g["data"] for g in store.list("goals")}
            vista = directivas.vista(directivas.leer_con_ilegibles(store, ahora)[0], goals, {})
        foco = vista.foco(scope)
        objetivos = {
            g["id"]: str(g["data"].get("title") or g["id"])
            for g in store.list("goals")
            if g["data"].get("scope") == scope
            and g["data"].get("type", "goal") == "goal"
            and g["data"].get("status") in (None, "activo")
            and (not foco or g["id"] in foco)
            and vista.bloqueo({"id": "", "scope": scope, "goal": g["id"]}) is None
        }
        if not paradas and not objetivos:
            continue  # no hay de dónde sacar
        at = iso(ahora)
        tid = f"REP-{scope}-{ahora:%m%d%H%M}"
        nombre = cfg.scopes[scope].name
        goal = min(foco or objetivos, default="")
        tarea = {
            "scope": scope,
            "owner": revision.revisor(scope, {}),
            "area": "coordinacion",
            "status": "frontier",
            "priority": 1,
            "title": i18n.t("Preparar más tareas para {0}").format(nombre),
            "desc": encargo(nombre, paradas, objetivos, max(1, min(hueco, NUEVAS_MAX))),
            "oracle": i18n.t("Hay tareas listas nuevas, o está dicho por qué no."),
            "repone": scope,
            **({"goal": goal} if goal else {}),
            "source": "ia:planificador",
            "blockedBy": [],
            "createdAt": at,
            "updatedAt": at,
            "timeline": [entrada(at, "frontier", POR)],
            "lastAction": {"at": at, "by": POR, "summary": i18n.t("Creada sola: faltan listas")},
        }
        try:
            store.set("tasks", tid, tarea, None)
        except VersionConflict:
            continue
        suyo.update(tarea=tid, at=at)
        hecho = True
    if datos != antes:
        store.set(*_REPONER, datos, doc["version"] if doc else None)
    return hecho
