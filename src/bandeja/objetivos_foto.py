"""La foto de los objetivos que acompaña a una pregunta sobre ellos: lo que le queda a cada proyecto
en marcha y qué cambió en los últimos 7 días, en titulares. Lo cumplido no sale ahí: tiene su propia
carta en el Feed, una por proyecto (`cumplidos`), que se quita al darla por vista.

Quien pregunta la pide con `objetivos: true` (`preguntas.py`). Se calcula al leer la Bandeja, del
tablero y sin modelo: enseña lo que hay ahora, no lo que había al preguntar.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from bandeja import i18n
from bandeja import objetivos_modelo as modelo
from bandeja.bandeja import MAZO
from bandeja.objetivos_arbol import Arbol
from bandeja.objetivos_vista import DIAS_CAMBIOS, en_foco, terminada
from bandeja.store import Store
from bandeja.tareas import estado as estado_tarea

PROYECTOS_MAX = 12
METAS_MAX = 20
TAREAS_MAX = 3  # las abiertas que se nombran en el detalle de un objetivo
NIVELES = ("semana", "mes")  # sin objetivos de semana, un proyecto enseña los del mes
# Lo que deja `objetivos_cambiar._resumen` en el historial
_CREADO = "creado ({0}, {1})"  # traducido al idioma de la app en ese momento
_ESTADO = re.compile(r"(?:^|; )status: .*? → '(\w+)'")
_FECHA = re.compile(r"(?:^|; )due: ")


def _cambio(g: dict[str, Any], desde: str) -> str | None:
    """El titular de lo que le pasó desde `desde`: lo que más cambia la foto manda."""
    estado = modelo.estado(g)
    if estado == "propuesto":
        return "propuesto"
    log = g.get("log")
    textos = [
        str(e.get("cambio") or "")
        for e in (log if isinstance(log, list) else [])
        if isinstance(e, dict) and str(e.get("at") or "") >= desde
    ]
    a = {m[1] for t in textos for m in _ESTADO.finditer(t)}
    if estado != "activo":
        return "fuera" if a & {"abandonado", "sustituido"} else None
    if "activo" in a or any(t.startswith(i18n.prefijos(_CREADO)) for t in textos):
        return "nuevo"
    return "fecha" if g.get("due") and any(_FECHA.search(t) for t in textos) else None


def _medida(kpi: dict[str, Any] | None) -> str:
    """«3 de 10 ventas», si el objetivo se mide con una cifra."""
    if not kpi or not isinstance(kpi.get("target"), int | float):
        return ""
    valor = kpi.get("value") if isinstance(kpi.get("value"), int | float) else 0
    de = i18n.t("{0} de {1}").format(valor, kpi["target"])
    return f"{de} {kpi.get('unit') or ''}".strip()


def _detalle(a: Arbol, i: str) -> dict[str, Any]:
    """Lo que sale al desplegar un objetivo. Solo lo que haya: un hueco no se enseña."""
    g = a.goals[i]
    abiertas = sorted(
        a.abiertas(i),
        key=lambda t: (estado_tarea(a.tasks[t]) != "running", t),
    )
    arriba = a.rama(i)[1:2]
    entero = str(g.get("title") or "")
    datos = {
        "entero": entero if g.get("short") and g["short"] != entero else "",
        "medida": _medida(a.progreso(i).kpi),
        "tareas": [str(a.tasks[t].get("title") or t) for t in abiertas[:TAREAS_MAX]],
        "sirve": str(a.goals[arriba[0]].get("short") or a.goals[arriba[0]].get("title") or "")
        if arriba
        else "",
    }
    return {k: v for k, v in datos.items() if v}


def _con_kpi(a: Arbol, i: str) -> bool:
    kpi = a.progreso(i).kpi
    return bool(kpi and isinstance(kpi.get("target"), int | float) and kpi["target"])


def cumplido(a: Arbol, i: str) -> bool:
    """Logrado, o activo y al 100 %: su cifra si la tiene; si no, todas sus tareas hechas."""
    estado = modelo.estado(a.goals[i])
    if estado != "activo":
        return estado == "logrado"
    pr = a.progreso(i)
    return pr.cumplido if _con_kpi(a, i) else pr.total > 0 and pr.hechas == pr.total


def _cuando(a: Arbol, i: str) -> str:
    """Desde cuándo está cumplido: cuando se dio por logrado o se cerró su última tarea."""
    log = [e for e in a.goals[i].get("log") or [] if isinstance(e, dict)]
    if modelo.estado(a.goals[i]) == "logrado":
        dichos = [e for e in log if "logrado" in _ESTADO.findall(str(e.get("cambio") or ""))]
        return max((str(e.get("at") or "") for e in dichos), default="")
    ids = {i, *a.descendientes(i)}
    fines = [f for t in a.tasks.values() if t.get("goal") in ids and (f := terminada(t))]
    return max(fines).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if fines else ""


def cumplidos(store: Store, scope: str | None, ahora: datetime) -> list[dict[str, Any]]:
    """Una carta por proyecto con sus objetivos cumplidos que la persona aún no ha visto. Un logrado
    de hace más de una semana ya no es noticia; uno activo al 100 % sale hasta que se ve."""
    goals = {d["id"]: d["data"] for d in store.list("goals")}
    tasks = {d["id"]: {"id": d["id"], **d["data"]} for d in store.list("tasks")}
    vistos = {d["id"] for d in store.list(MAZO) if d["data"].get("estado") == "descartada"}
    desde = (ahora - timedelta(days=DIAS_CAMBIOS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    for sid in sorted({str(g["scope"]) for g in goals.values() if g.get("scope")}):
        if scope and sid != scope:
            continue
        a = Arbol(goals, tasks, sid)
        suyos = [
            (cuando, i)
            for i in a.goals
            if f"l:{i}" not in vistos
            and cumplido(a, i)
            and ((cuando := _cuando(a, i)) >= desde or modelo.estado(a.goals[i]) == "activo")
        ]
        if not suyos:
            continue
        suyos.sort(reverse=True)
        ids = [i for _, i in suyos]
        huella = hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()[:12]
        metas = [{**_meta(a, i, None, ""), "estado": "logrado"} for i in ids]
        out.append(
            {
                "key": f"l:{sid}:{huella}",  # con otro cumplido más, es otra carta
                "id": f"{sid}:{huella}",
                "tipo": "cumplido",
                "scope": sid,
                "title": metas[0]["titulo"]
                if len(metas) == 1
                else i18n.t("{0} objetivos cumplidos").format(len(metas)),
                "since": suyos[0][0],
                "version": 0,
                "metas": metas,
                "vistos": [f"l:{i}" for i in ids],  # lo que se apunta al darla por vista
            }
        )
    return out


def _meta(a: Arbol, i: str, cambio: str | None, hoy: str) -> dict[str, Any]:
    g = a.goals[i]
    estado = modelo.estado(g)
    pr = a.progreso(i)
    due = g.get("due") if isinstance(g.get("due"), str) else None
    return {
        "id": i,
        "titulo": str(g.get("short") or g.get("title") or i),
        "estado": estado if estado in (*modelo.VIVOS, "logrado") else "fuera",
        "hechas": pr.hechas,
        "total": pr.total,
        **({"pct": pr.pct} if _con_kpi(a, i) else {}),  # con cifra propia, manda ella
        "due": due,
        "vencido": estado == "activo" and bool(due) and str(due)[:10] < hoy,
        "cambio": cambio,
        "detalle": _detalle(a, i),
    }


def _metas(a: Arbol, nivel: str, desde: str, hoy: str) -> list[dict[str, Any]]:
    out = []
    for i in sorted(a.goals, key=lambda i: (a.efectivo(i), i)):
        g = a.goals[i]
        estado = modelo.estado(g)
        cambio = _cambio(g, desde)
        if modelo.horizonte(g) != nivel or cumplido(a, i):
            continue
        if estado not in modelo.VIVOS and cambio is None:
            continue
        out.append(_meta(a, i, cambio, hoy))
    return out[:METAS_MAX]


def foto(
    store: Store, ahora: datetime, nombres: Mapping[str, str], primero: str = ""
) -> dict[str, Any] | None:
    """Los proyectos en foco (sin foco puesto, todos los que tienen objetivos), con `primero`
    delante. `None` si ninguno tiene nada que enseñar."""
    goals = {d["id"]: d["data"] for d in store.list("goals")}
    tasks = {d["id"]: {"id": d["id"], **d["data"]} for d in store.list("tasks")}
    config = store.get("config", "main")
    scopes = {d["id"]: d["data"] for d in store.list("scopes")}
    con_objetivos = {str(g["scope"]) for g in goals.values() if g.get("scope")}
    sids = en_foco(config["data"] if config else {}) or sorted(con_objetivos)
    desde = (ahora - timedelta(days=DIAS_CAMBIOS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    hoy = ahora.astimezone().date().isoformat()
    proyectos = []
    for sid in dict.fromkeys([*([primero] if primero in con_objetivos else []), *sids]):
        a = Arbol(goals, tasks, sid)
        metas = next((m for n in NIVELES if (m := _metas(a, n, desde, hoy))), [])
        if metas:
            scope = scopes.get(sid, {})
            nombre = nombres.get(sid) or scope.get("name") or sid
            proyectos.append(
                {"id": sid, "nombre": nombre, "color": scope.get("color"), "metas": metas}
            )
    return {"proyectos": proyectos[:PROYECTOS_MAX]} if proyectos else None


def poner(
    store: Store, items: dict[str, Any], ahora: datetime, nombres: Mapping[str, str]
) -> dict[str, Any]:
    """`Extension.editar_bandeja`: añade `objetivos` a las preguntas que la pidieron."""

    def pide(it: dict[str, Any]) -> bool:
        return any(isinstance(q, dict) and q.get("objetivos") is True for q in it["questions"])

    chat = items.get("preguntas_chat") or []
    if not any(pide(it) for it in chat):
        return items
    return {
        **items,
        "preguntas_chat": [
            {**it, "objetivos": foto(store, ahora, nombres, str(it.get("scope") or ""))}
            if pide(it)
            else it
            for it in chat
        ],
    }
