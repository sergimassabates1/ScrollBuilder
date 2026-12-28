"""Cómo va cada proyecto, en una sola lectura: su objetivo, sus pasos y si avanza o está parado.

La usan la vista «Proyectos» y «Tus proyectos», al lado del Feed; `hayParados` sirve para avisar
en la barra. Solo lee y no gasta suscripción.

Con algo en marcha, «avanza». Sin nada en marcha, «parado» si algo espera una respuesta, o si han
pasado más de 7 días desde lo último terminado de su objetivo (sin nada terminado, desde que se
puso). Sin objetivo no hay estado.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from bandeja import objetivos_modelo as modelo
from bandeja.bandeja import preguntas_chat
from bandeja.objetivos_arbol import Arbol
from bandeja.store import Store
from bandeja.tareas import espera_al_usuario, instante_o_none, lane_vivo
from bandeja.tareas import estado as estado_tarea

DIAS = timedelta(days=7)
EN_EL_RESUMEN = 3
LISTA_MAX = 10
# El objetivo que se enseña en grande: el del mes; sin él, el destino, la semana o el día.
PREFERENCIA = ("mes", "destino", "semana", "dia")
ORDEN_RESUMEN = {"parado": 0, None: 1, "avanza": 2}  # lo que pide algo a la persona, delante


def _cuando(valor: Any) -> datetime | None:
    cuando = instante_o_none(valor)
    return cuando.replace(tzinfo=UTC) if cuando and not cuando.tzinfo else cuando


def _terminada(t: Mapping[str, Any]) -> datetime | None:
    """Cuándo se cerró una tarea hecha; las cerradas sin fecha propia, por su última acción."""
    accion = t.get("lastAction")
    for valor in (
        t.get("doneAt"),
        t.get("doneOn"),
        accion.get("at") if isinstance(accion, dict) else None,
        t.get("updatedAt"),
    ):
        if cuando := _cuando(valor):
            return cuando
    return None


def _puesto(goal: Mapping[str, Any]) -> datetime | None:
    """Cuándo se puso el objetivo: la primera entrada de su historial."""
    log = goal.get("log")
    primera = log[0] if isinstance(log, list) and log else None
    return _cuando(primera.get("at") if isinstance(primera, dict) else goal.get("createdAt"))


def _objetivo(arbol: Arbol) -> str | None:
    activos = [i for i in arbol.goals if arbol.activo(i)]
    return min(
        activos,
        key=lambda i: (
            PREFERENCIA.index(modelo.horizonte(arbol.goals[i])),
            modelo.orden(arbol.goals[i]),
            i,
        ),
        default=None,
    )


def _solo_avisa(preguntas: Any) -> bool:
    """Todo son avisos para leer: no paran nada."""
    lista = [p for p in preguntas or [] if isinstance(p, dict)]
    return bool(lista) and all(p.get("informativo") is True for p in lista)


def _texto(preguntas: Any, si_no: str) -> str:
    for p in preguntas or []:
        if isinstance(p, dict) and p.get("question"):
            return str(p["question"])
    return si_no


def resumen(store: Store, proyectos: Mapping[str, str], ahora: datetime) -> dict[str, Any]:
    """`proyectos` (id → nombre) en su orden; en `resumen`, los ids de los que salen junto al Feed
    (tres como mucho, primero los parados), y en `hayParados`, si alguno lo está."""
    docs = store.list("goals")
    goals = {d["id"]: d["data"] for d in docs}
    versiones = {d["id"]: d["version"] for d in docs}
    tasks = {d["id"]: {"id": d["id"], **d["data"]} for d in store.list("tasks")}
    colores = {d["id"]: d["data"].get("color") for d in store.list("scopes")}

    esperan: dict[str, list[dict[str, Any]]] = {}
    con_carta: set[str] = set()  # tareas que ya cuentan por su pregunta
    for tid, t in tasks.items():
        q = t.get("question")
        if estado_tarea(t) != "done" and espera_al_usuario(t) and isinstance(q, dict):
            con_carta.add(tid)
            esperan.setdefault(str(t.get("scope")), []).append(
                {"titulo": str(q.get("text") or t.get("title") or tid), "tarea": tid}
            )
    for p in preguntas_chat(store, None, ahora):
        if not _solo_avisa(p["questions"]) and p["task"] not in con_carta:
            esperan.setdefault(p["scope"], []).append(
                {"titulo": _texto(p["questions"], p["title"]), "tarea": p["task"]}
            )

    # Lo que se está haciendo: tareas con su latido y conversaciones con un turno en marcha.
    en_marcha: dict[str, list[str]] = {}
    for t in tasks.values():
        if estado_tarea(t) == "running" and lane_vivo(t, ahora):
            en_marcha.setdefault(str(t.get("scope")), []).append(str(t.get("title") or t["id"]))
    for run in store.query("runs", [("status", "==", "running")], sin=("steps",)):
        sesion = store.get("sessions", str(run["data"].get("session") or ""))
        if sesion:
            s = sesion["data"]
            tarea = tasks.get(str(s.get("task") or ""), {})
            titulo = tarea.get("title") or s.get("title")
            if titulo:
                en_marcha.setdefault(str(s.get("scope")), []).append(str(titulo))

    out: list[dict[str, Any]] = []
    for sid, nombre in proyectos.items():
        arbol = Arbol(goals, tasks, sid)
        gid = _objetivo(arbol)
        hechas = sorted(
            (
                (cuando, t)
                for t in arbol.tasks.values()
                if estado_tarea(t) == "done" and (cuando := _terminada(t))
            ),
            key=lambda x: (x[0], x[1]["id"]),
            reverse=True,
        )
        ahora_en = en_marcha.get(sid, [])
        le_esperan = esperan.get(sid, [])
        objetivo = None
        como: str | None = None
        if gid:
            g = arbol.goals[gid]
            pr = arbol.progreso(gid)
            cifra = pr.kpi if pr.kpi and isinstance(pr.kpi.get("target"), int | float) else None
            objetivo = {
                "id": gid,
                "titulo": str(g.get("title") or gid),
                "due": g.get("due"),
                "version": versiones[gid],
                "hechos": pr.hechas,
                "total": pr.total,
                "cifra": {
                    "valor": cifra.get("value") or 0,
                    "meta": cifra["target"],
                    "unidad": str(cifra.get("unit") or ""),
                }
                if cifra
                else None,
            }
            suyos = {gid, *arbol.descendientes(gid)}
            desde = next((c for c, t in hechas if t.get("goal") in suyos), None) or _puesto(g)
            if ahora_en:
                como = "avanza"
            elif le_esperan or desde is None or ahora - desde > DIAS:
                como = "parado"
            else:
                como = "avanza"
        out.append(
            {
                "id": sid,
                "nombre": nombre,
                "color": colores.get(sid),
                "estado": como,
                "ahora": ahora_en[0] if ahora_en else None,
                "objetivo": objetivo,
                "esperan": le_esperan[:LISTA_MAX],
                "hecho": [
                    {"id": t["id"], "titulo": str(t.get("title") or t["id"])}
                    for c, t in hechas[:LISTA_MAX]
                    if ahora - c <= DIAS
                ],
            }
        )
    delante = sorted(out, key=lambda p: ORDEN_RESUMEN[p["estado"]])
    return {
        "proyectos": out,
        "resumen": [p["id"] for p in delante[:EN_EL_RESUMEN]],
        "hayParados": any(p["estado"] == "parado" for p in out),
    }
