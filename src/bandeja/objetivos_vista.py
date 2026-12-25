"""Lo que la vista «Objetivos» y la carta «Nuevo objetivo» leen del árbol, y aceptar
o descartar uno.

El orden lo calcula el servidor (`objetivos_arbol`): la vista no recalcula prioridades.

- `GET /api/objetivos`: por proyecto con objetivos, «Ahora», «Después», su mes y su destino,
  cada objetivo con progreso, bloqueo y rango, los cambios de 7 días y los propuestos.
- `POST /api/objetivos/{id}/decidir`: `{if_version, accion: aceptar|descartar, motivo?}`. La
  persona acepta (pasa a `activo`) o descarta (pasa a `abandonado`) un objetivo propuesto.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime, timedelta
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import i18n
from bandeja import objetivos_cambiar as cambiar
from bandeja import objetivos_modelo as modelo
from bandeja.bandeja import _apartada
from bandeja.objetivos_arbol import Arbol, rango_texto
from bandeja.store import Doc, Store
from bandeja.tareas import es_ia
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


def _en_foco(config: dict[str, Any]) -> list[str]:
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
    foco = _en_foco(config["data"] if config else {})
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
