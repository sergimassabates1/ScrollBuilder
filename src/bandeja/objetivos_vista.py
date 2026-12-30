"""Lo que la vista «Objetivos» y la carta «Nuevo objetivo» leen del árbol, y aceptar
o descartar uno.

El orden lo calcula el servidor (`objetivos_arbol`): la vista no recalcula prioridades.

- `GET /api/objetivos`: por proyecto con objetivos, «Ahora», «Después», su mes y su destino,
  cada objetivo con progreso, bloqueo y rango, los cambios de 7 días y los propuestos.
- `POST /api/objetivos/{id}/decidir`: `{if_version, accion: aceptar|descartar, motivo?}`. La
  persona acepta (pasa a `activo`) o descarta (pasa a `abandonado`) un objetivo propuesto.
- `como_van` (`GET /api/proyectos-estado`): cada proyecto con su objetivo en grande, sus pasos y
  si avanza o está parado, para la vista «Proyectos», «Tus proyectos» y la barra (`hayParados`).
  En `paran`, las preguntas de un proyecto parado: el Feed las pone las primeras y lo dice.
  Con algo en marcha, «avanza». Sin nada en marcha, «parado» si algo espera una respuesta, o si han
  pasado más de 7 días desde lo último terminado de su objetivo y desde que se puso activo (lo
  que sea más reciente). Sin objetivo, o sin saber desde cuándo y sin nada hecho, no hay estado.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import i18n, objetivos_momento
from bandeja import objetivos_cambiar as cambiar
from bandeja import objetivos_modelo as modelo
from bandeja.bandeja import MAZO, _apartada, _item, _pospuesta, preguntas_chat
from bandeja.objetivos_arbol import Arbol, rango_texto
from bandeja.store import Doc, Store
from bandeja.tareas import es_ia, espera_al_usuario, instante_o_none, lane_vivo
from bandeja.tareas import estado as estado_tarea

Handler = Callable[[Request], Awaitable[Response]]
DIAS_CAMBIOS = 7
DESPUES = 2
CORTOS = ("dia", "semana", "mes")
SIRVE_A_MAX = 6  # el árbol llega a 4 niveles; el tope solo protege de un ciclo
TITULO_MAX = 140  # lo que se lee en la lista de pospuestas


def _ficha(a: Arbol, i: str) -> dict[str, Any]:
    g = a.goals[i]
    pr = a.progreso(i)
    tareas = [
        {"id": t, "title": a.tasks[t].get("title"), "status": estado_tarea(a.tasks[t])}
        for t in sorted(
            (k for k, x in a.tasks.items() if x.get("goal") == i),
            key=lambda k: (estado_tarea(a.tasks[k]) == "done", k),
        )
    ]
    return {
        "id": i,
        "title": g.get("title"),
        "short": g.get("short"),
        "horizon": modelo.horizonte(g),
        "status": modelo.estado(g),
        "deLaPersona": modelo.de_la_persona(g),
        "due": g.get("due"),
        "rango": rango_texto(a.efectivo(i)) if a.activo(i) else None,
        "bloqueadoPor": [
            {
                "id": d,
                "title": a.goals[d].get("short") or a.goals[d].get("title"),
                "pct": a.progreso(d).pct,
            }
            for d in a.bloqueado_por(i)
        ],
        "sirveA": [
            {"id": x, "title": a.goals[x].get("title"), "horizon": modelo.horizonte(a.goals[x])}
            for x in a.rama(i)[1:]
        ],
        "hechas": pr.hechas,
        "total": pr.total,
        "pct": pr.pct,
        "kpi": pr.kpi,
        "experiment": g.get("experiment"),
        "tareas": tareas,
        "log": list(reversed(g.get("log") or [])),
    }


def _ahora_y_despues(a: Arbol) -> tuple[str | None, list[str]]:
    activos = sorted((i for i in a.goals if a.activo(i)), key=lambda i: (a.efectivo(i), i))
    for hz in CORTOS:
        del_horizonte = [i for i in activos if modelo.horizonte(a.goals[i]) == hz]
        libres = [i for i in del_horizonte if not a.bloqueado_por(i)]
        if del_horizonte:
            ahora = libres[0] if libres else None
            resto = [i for i in del_horizonte if i != ahora]
            return ahora, resto[:DESPUES]
    return None, []


def empresa(a: Arbol, scope: dict[str, Any], foco: bool, desde: datetime) -> dict[str, Any]:
    """Un proyecto en la vista (la clave `empresas` de la respuesta son sus proyectos)."""
    ahora, despues = _ahora_y_despues(a)
    base = ahora or (despues[0] if despues else None)
    rama = a.rama(base)[1:] if base else []
    cambios = []
    for i, g in a.goals.items():
        for e in g.get("log") or []:
            if isinstance(e, dict) and str(e.get("at", "")) >= desde.strftime("%Y-%m-%dT%H:%M:%SZ"):
                cambios.append({**e, "objetivo": i, "title": g.get("short") or g.get("title")})
    cambios.sort(key=lambda e: str(e.get("at")), reverse=True)
    sin = sum(
        1
        for t in a.tasks.values()
        if estado_tarea(t) in ("frontier", "pending", "running")
        and es_ia(t)
        and t.get("later") is not True
        and not a.activo(t.get("goal"))
    )
    return {
        "scope": a.scope,
        "name": scope.get("name") or a.scope,
        "color": scope.get("color"),
        "to": scope.get("to"),
        "enFoco": foco,
        "ahora": _ficha(a, ahora) if ahora else None,
        "todoBloqueado": ahora is None and bool(despues),
        "despues": [_ficha(a, i) for i in despues],
        "mes": next((_ficha(a, i) for i in rama if modelo.horizonte(a.goals[i]) == "mes"), None),
        "destino": next(
            (_ficha(a, i) for i in rama if modelo.horizonte(a.goals[i]) == "destino"), None
        ),
        "propuestos": [
            _ficha(a, i) | {"version": None}
            for i in sorted(a.goals, key=lambda i: (a.camino(i), i))
            if modelo.estado(a.goals[i]) == "propuesto"
        ],
        "cambios": cambios,
        "sinObjetivo": sin,
        "hayObjetivos": any(modelo.estado(g) in modelo.VIVOS for g in a.goals.values()),
    }


def en_foco(config: dict[str, Any]) -> list[str]:
    foco = config.get("focus")
    if isinstance(foco, list):
        return [s for s in foco if isinstance(s, str) and s]
    return [foco] if isinstance(foco, str) and foco else []


def vista(
    store: Store,
    ahora: datetime,
    *,
    nombres: dict[str, str] | None = None,
    sin_foco_todos: bool = True,
) -> dict[str, Any]:
    """Los proyectos en foco (`config/main.focus`) y después los demás con objetivos. Sin foco
    puesto, todos cuentan como en foco (salvo con `sin_foco_todos=False`)."""
    goals = {d["id"]: d["data"] for d in store.list("goals")}
    tasks = {d["id"]: {"id": d["id"], **d["data"]} for d in store.list("tasks")}
    config = store.get("config", "main")
    foco = en_foco(config["data"] if config else {})
    scopes = {d["id"]: d["data"] for d in store.list("scopes")}
    for sid, nombre in (nombres or {}).items():
        scopes[sid] = {"name": nombre, **scopes.get(sid, {})}
    versiones = store.versiones("goals")
    con_objetivos = {g.get("scope") for g in goals.values() if modelo.es_objetivo(g)}
    out = []
    for sid in [*foco, *sorted(s for s in con_objetivos if s and s not in foco)]:
        e = empresa(
            Arbol(goals, tasks, sid),
            scopes.get(sid, {}),
            sid in foco or (sin_foco_todos and not foco),
            ahora - timedelta(days=DIAS_CAMBIOS),
        )
        for p in e["propuestos"]:
            p["version"] = versiones.get(p["id"])
        out.append(e)
    return {"empresas": out}


# --- cómo va cada proyecto ----------------------------------------------------------------------

SIN_AVANZAR = timedelta(days=DIAS_CAMBIOS)
EN_EL_RESUMEN = 3
LISTA_MAX = 10
# El objetivo que se enseña en grande: el del mes; sin él, el destino, la semana o el día.
PREFERENCIA = ("mes", "destino", "semana", "dia")
ORDEN_RESUMEN = {"parado": 0, None: 1, "avanza": 2}  # lo que pide algo a la persona, delante
# Así apunta `objetivos_cambiar` una activación. Desde `None` no lo es: sin estado ya estaba activo.
ACTIVADO = re.compile(r"status: '[a-z]+' → 'activo'")


def _cuando(valor: Any) -> datetime | None:
    cuando = instante_o_none(valor)
    return cuando.replace(tzinfo=UTC) if cuando and not cuando.tzinfo else cuando


def terminada(t: Mapping[str, Any]) -> datetime | None:
    """Cuándo se cerró una tarea hecha: `doneAt`; con solo `doneOn`, el final de ese día (hora del
    equipo); sin ninguno, `updatedAt`. `lastAction` no: colgarla de un objetivo no es avanzar."""
    if cuando := _cuando(t.get("doneAt")):
        return cuando
    try:
        dia = date.fromisoformat(str(t.get("doneOn")))
    except ValueError:
        return _cuando(t.get("updatedAt"))
    return datetime(dia.year, dia.month, dia.day, 23, 59, 59).astimezone()


def _activo_desde(goal: Mapping[str, Any]) -> datetime | None:
    """Desde cuándo está activo: `activeAt` y, en los de antes, la entrada del historial que lo
    activó (o lo creó ya activo). None si no se puede saber."""
    if cuando := _cuando(goal.get("activeAt")):
        return cuando
    log = goal.get("log")
    creado = i18n.prefijos("creado ({0}, {1})")
    for entrada in reversed(log if isinstance(log, list) else []):
        if not isinstance(entrada, dict):
            continue
        cambio = str(entrada.get("cambio") or "")
        nacio_activo = cambio.startswith(creado) and cambio.endswith(", activo)")
        if nacio_activo or ACTIVADO.search(cambio):
            return _cuando(entrada.get("at"))
    return None


def _en_grande(arbol: Arbol) -> str | None:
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


def _primera_pregunta(preguntas: Any, si_no: str) -> str:
    for p in preguntas or []:
        if isinstance(p, dict) and p.get("question"):
            return str(p["question"])
    return si_no


def _esperan(
    store: Store, docs: list[Doc], ahora: datetime, aparta: bool
) -> dict[str, list[dict[str, Any]]]:
    """Por proyecto, lo que espera una respuesta y dónde se contesta: su carta del Feed (`feed`),
    la ficha de su tarea (`tarea`) o su conversación (`chat`). `tarde`: la persona lo dejó para
    más tarde. `aparta`: este Feed aparta lo que aún no toca."""
    mazo = {d["id"]: d["data"] for d in store.list(MAZO)}
    tareas = []
    for d in docs:
        t = d["data"]
        abierta = estado_tarea(t) != "done" and espera_al_usuario(t)
        if abierta and isinstance(t.get("question"), dict):
            tareas.append((d, _item(d)))
    chats = preguntas_chat(store, None, ahora)
    apartadas: set[str] = set()
    if aparta:
        listas = {"preguntas": [i for _, i in tareas], "preguntas_chat": chats}
        apartadas = objetivos_momento.apartadas(store, listas, ahora)

    out: dict[str, list[dict[str, Any]]] = {}
    con_carta: set[str] = set()  # tareas que ya cuentan por su pregunta
    for d, item in tareas:
        t = d["data"]
        marca = _apartada(mazo.get(item["key"]), ahora)
        if marca == "descartada":
            continue
        con_carta.add(d["id"])
        tarde = marca == "pospuesta" or _pospuesta(t, ahora) or item["key"] in apartadas
        out.setdefault(item["scope"], []).append(
            {
                "titulo": item["text"] or item["title"],
                "tarea": d["id"],
                "carta": d["id"],
                "clave": item["key"],
                "donde": "feed" if not tarde and t.get("status") == "blocked-question" else "tarea",
                "tarde": tarde,
            }
        )
    for p in chats:
        marca = _apartada(mazo.get(p["key"]), ahora)
        if marca == "descartada" or p["task"] in con_carta or _solo_avisa(p["questions"]):
            continue
        tarde = marca == "pospuesta" or p["key"] in apartadas
        out.setdefault(p["scope"], []).append(
            {
                "titulo": _primera_pregunta(p["questions"], p["title"]),
                "tarea": p["task"],
                "carta": p["id"],
                "clave": p["key"],
                "sesion": p["session"],
                "donde": "chat" if tarde else "feed",
                "tarde": tarde,
            }
        )
    return out


def como_van(
    store: Store,
    proyectos: Mapping[str, str],
    ahora: datetime,
    *,
    aparta: bool = False,
    asignado: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """`proyectos` (id → nombre), primero los que más tokens tienen (`orden_proyectos`) y, a
    igualdad, en su orden; en `resumen`, los ids de los que salen junto al Feed (tres como mucho, en
    ese mismo orden; si ninguno tiene nada asignado, primero los parados), y en `hayParados`, si
    alguno lo está."""
    de = asignado or {}
    docs = store.list("goals")
    goals = {d["id"]: d["data"] for d in docs}
    versiones = {d["id"]: d["version"] for d in docs}
    tareas = store.list("tasks")
    tasks = {d["id"]: {"id": d["id"], **d["data"]} for d in tareas}
    colores = {d["id"]: d["data"].get("color") for d in store.list("scopes")}
    esperan = _esperan(store, tareas, ahora, aparta)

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
        gid = _en_grande(arbol)
        hechas = sorted(
            (
                (cuando, t)
                for t in arbol.tasks.values()
                if estado_tarea(t) == "done" and (cuando := terminada(t))
            ),
            key=lambda x: (x[0], x[1]["id"]),
            reverse=True,
        )
        ahora_en = en_marcha.get(sid, [])
        le_esperan = esperan.get(sid, [])
        objetivo = None
        como: str | None = None
        sin_esperar: str | None = None  # cómo quedaría contestado todo lo que espera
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
            ultima = next((c for c, t in hechas if t.get("goal") in suyos), None)
            # La más reciente de las dos: reactivarlo hoy también vuelve a contar.
            desde = max((c for c in (ultima, _activo_desde(g)) if c), default=None)
            if ahora_en:
                como = sin_esperar = "avanza"
            else:
                if desde is not None:  # sin saber desde cuándo, no se dice nada
                    sin_esperar = "parado" if ahora - desde > SIN_AVANZAR else "avanza"
                como = "parado" if le_esperan else sin_esperar
        out.append(
            {
                "id": sid,
                "nombre": nombre,
                "color": colores.get(sid),
                "asignado": round(de.get(sid, 0.0), 2),
                "estado": como,
                "estadoSin": sin_esperar,
                "ahora": ahora_en[0] if ahora_en else None,
                "ultimo": str(hechas[0][1].get("title") or hechas[0][1]["id"]) if hechas else None,
                "objetivo": objetivo,
                "esperan": le_esperan[:LISTA_MAX],
                "esperanN": len(le_esperan),
                # Las cartas que lo tienen parado: el Feed las pone las primeras.
                "paran": [e["clave"] for e in le_esperan if not e["tarde"]]
                if como == "parado"
                else [],
                "hecho": [
                    {"id": t["id"], "titulo": str(t.get("title") or t["id"])}
                    for c, t in hechas[:LISTA_MAX]
                    if ahora - c <= SIN_AVANZAR
                ],
            }
        )
    out.sort(key=lambda p: -p["asignado"])
    hay_asignado = any(p["asignado"] > 0 for p in out)
    delante = out if hay_asignado else sorted(out, key=lambda p: ORDEN_RESUMEN[p["estado"]])
    return {
        "proyectos": out,
        "resumen": [p["id"] for p in delante[:EN_EL_RESUMEN]],
        "hayParados": any(p["estado"] == "parado" for p in out),
    }


# --- la carta «Nuevo objetivo» ----------------------------------------------------------------


def _sirve_a(goals: dict[str, dict[str, Any]], g: dict[str, Any]) -> list[dict[str, Any]]:
    """Los objetivos a los que sirve, del padre hacia arriba (con tope por si hubiera un ciclo)."""
    out: list[dict[str, Any]] = []
    visto: set[str] = set()
    p = modelo.padre(g)
    while p and p in goals and p not in visto and len(out) < SIRVE_A_MAX:
        visto.add(p)
        out.append(
            {
                "id": p,
                "title": goals[p].get("title"),
                "short": goals[p].get("short"),
                "horizon": modelo.horizonte(goals[p]),
            }
        )
        p = modelo.padre(goals[p])
    return out


def _carta(d: Doc, goals: dict[str, dict[str, Any]]) -> dict[str, Any]:
    g = d["data"]
    log = [e for e in g.get("log") or [] if isinstance(e, dict) and e.get("at")]
    return {
        "key": f"o:{d['id']}",
        "id": d["id"],
        "tipo": "objetivo",
        "scope": str(g.get("scope") or ""),
        "title": str(g.get("title") or d["id"]),
        "short": g.get("short"),
        "horizon": modelo.horizonte(g),
        "due": g.get("due"),
        "kpi": g.get("kpi"),
        "experiment": g.get("experiment") if isinstance(g.get("experiment"), dict) else None,
        "sirveA": _sirve_a(goals, g),
        "since": str(log[0]["at"]) if log else "",
        "version": d["version"],
    }


def propuestos(store: Store, scope: str | None) -> list[dict[str, Any]]:
    """Los objetivos propuestos, con la forma de su carta."""
    docs = store.list("goals")
    goals = {d["id"]: d["data"] for d in docs}
    return [
        _carta(d, goals)
        for d in docs
        if modelo.es_objetivo(d["data"])
        and modelo.estado(d["data"]) == "propuesto"
        and (not scope or d["data"].get("scope") == scope)
    ]


def apartar(
    lista: list[dict[str, Any]],
    apartadas: dict[str, dict[str, Any]],
    ahora: datetime,
    titulo: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Las tarjetas que siguen en el mazo y las pospuestas (con su hora), en la forma de
    `pospuestas_mazo` de la bandeja."""
    quedan: list[dict[str, Any]] = []
    pospuestas: list[dict[str, Any]] = []
    for it in lista:
        estado = apartadas.get(it["key"])
        apartada = _apartada(estado, ahora)
        if apartada is None:
            quedan.append(it)
        elif apartada == "pospuesta" and estado:
            pospuestas.append(
                {
                    "key": it["key"],
                    "tipo": it["tipo"],
                    "id": it["id"],
                    "title": str(it[titulo])[:TITULO_MAX],
                    "scope": it["scope"],
                    "hasta": estado["hasta"],
                    "version": it["version"],  # lo necesita decidir un objetivo desde la lista
                    **(
                        {k: it[k] for k in ("scopes", "reglas") if k in it}
                    ),  # para el filtro de empresa
                }
            )
    return quedan, pospuestas


def rutas(
    store: Store,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
    version: Callable[[dict[str, Any]], int],
    ahora: Callable[[], datetime],
    ver: Callable[[], dict[str, Any]],
    quien: str,
    origen: str,
) -> Sequence[BaseRoute]:
    """`ver` arma la respuesta de `GET /api/objetivos`; `quien` y `origen` van al historial."""

    @protegido(False)
    async def leer(request: Request) -> Response:
        return JSONResponse(ver())

    @protegido(True)
    async def decidir(request: Request) -> Response:
        body = await leer_json(request)
        accion = body.get("accion")
        if accion not in ("aceptar", "descartar"):
            raise ValueError("accion debe ser aceptar o descartar")
        gid = request.path_params["id"]
        doc = store.get(cambiar.COLL, gid)
        if doc is None:
            raise KeyError(gid)
        if modelo.estado(doc["data"]) != "propuesto":
            raise ValueError(f"{gid} no está propuesto")
        motivo = str(body.get("motivo") or "").strip()
        sujeto = i18n.t(quien)
        sujeto = sujeto[:1].upper() + sujeto[1:]
        por_defecto = i18n.t("{0} lo acepta" if accion == "aceptar" else "{0} lo descarta")
        nuevo = cambiar.cambiar(
            store,
            gid,
            # Al aceptarlo pasa a ser de la persona: solo ella cambia después su meta.
            {"status": "activo", "decidedBy": "yo"}
            if accion == "aceptar"
            else {"status": "abandonado"},
            by="yo",
            motivo=motivo or por_defecto.format(sujeto),
            origen=origen,
            ahora=ahora(),
            if_version=version(body),
            origenes=(origen, *modelo.ORIGENES),
            quien=quien,
        )
        return JSONResponse(nuevo)

    return [
        Route("/api/objetivos", leer),
        Route("/api/objetivos/{id}/decidir", decidir, methods=["POST"]),
    ]
