"""«En directo»: lo que corre de verdad y lo que espera a la persona (lógica, sin web).

El tablero dice qué tareas están en `running`, no si hay alguien detrás. Aquí se cuenta lo que
corre:

- `vista`: una fila por run vivo (en cola o corriendo y con su proceso ahí): quién, qué tarea, con
  qué modelo, cuántos minutos hace de su última actividad (la última escritura de su log) y sus
  ayudantes. Con las tareas «sin proceso» y, si la instalación lo sabe, por qué no arranca nada.
- `clasificar`: cada tarea en `running` es `run` (hay un run vivo sobre ella), `mano` (sin run, pero
  su lane latió hace menos de 2 h: una sesión abierta aparte) o `sin` (reclamada y sin nadie).
- `humanas`: lo que solo la persona puede hacer, con el trabajo que frena y desde cuándo espera.

Lo propio de cada instalación (quién es cada quién, por qué no lanza su lanzador, cuándo toca un
recordatorio) entra como argumento.
"""

from __future__ import annotations

import contextlib
import os
import re
from collections.abc import Callable, Collection
from datetime import UTC, datetime, timedelta
from typing import Any

from bandeja import ciclo, i18n, proyectos, recordatorios
from bandeja.runner import arranque, pid_vivo
from bandeja.store import Store
from bandeja.tareas import (
    bloquea_a_otras,
    es_ia,
    es_recordatorio,
    espera_al_usuario,
)

ACTIVO = timedelta(hours=2)  # un lane que late dentro de esta ventana es una sesión viva a mano
_ANTIGUOS = {"backlog": "pending", "todo": "frontier", "progress": "running"}  # los de la web
_ESTADOS = {"pending", "frontier", "running", "blocked-question", "done", "failed", "cancelled"}

# Quién trabaja, a partir del `owner` o `agent` de la sesión o del `lane`: «CPO», «Claude»…
Persona = Callable[[str | None], str]
# (run, sesión, id del run)
Vivo = tuple[dict[str, Any], dict[str, Any], str]


def estado(t: dict[str, Any]) -> str:
    """Como lo pinta la web: los nombres antiguos se traducen y lo desconocido está listo."""
    s = t.get("status")
    s = _ANTIGUOS.get(s, s) if isinstance(s, str) else None
    return s if s in _ESTADOS else "frontier"


def foco(store: Store) -> set[str]:
    cfg = store.get("config", "main")
    f = cfg["data"].get("focus") if cfg else None
    if isinstance(f, list):
        return {x for x in f if isinstance(x, str) and x}
    return {f} if isinstance(f, str) and f else set()


def pausada(t: dict[str, Any], scopes: dict[str, dict[str, Any]], en_foco: set[str]) -> bool:
    """Aparcada: con `later` o de una empresa fuera del foco."""
    s = scopes.get(str(t.get("scope") or "")) or {}
    return bool(t.get("later")) or (
        s.get("type") == "company" and str(t.get("scope")) not in en_foco
    )


def natural(id_: str) -> list[tuple[int, int, str]]:
    """Clave de orden de un id como en la web (numérico): T-9 antes que T-10."""
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.findall(r"\d+|\D+", id_)]


def _fecha(valor: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def iso(d: datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- lo que corre --------------------------------------------------------------------------------


def _proceso_vivo(run: dict[str, Any]) -> bool:
    """Un run `running` con pid guardado: el proceso sigue ahí y es el mismo (pid + arranque). Sin
    pid (aún no arrancó, o de una versión anterior) se fía del estado del run."""
    if run.get("status") != "running":
        return True
    pid = run.get("pid")
    if not isinstance(pid, int):
        return True
    if not pid_vivo(pid):
        return False
    inicio = run.get("pidStart")
    return not isinstance(inicio, int) or arranque(pid) == inicio


def _ultima_actividad(run: dict[str, Any], sesion: dict[str, Any]) -> datetime | None:
    """Última escritura del log del run; sin log, cuando empezó o el último mensaje de la sesión."""
    candidatas: list[datetime] = []
    ruta = run.get("log")
    if isinstance(ruta, str) and ruta:
        with contextlib.suppress(OSError):
            candidatas.append(datetime.fromtimestamp(os.stat(ruta).st_mtime, tz=UTC))
    for campo in (run.get("startedAt"), run.get("createdAt"), sesion.get("lastMessageAt")):
        d = _fecha(campo) if campo else None
        if d is not None:
            candidatas.append(d)
    return max(candidatas) if candidatas else None


def runs_vivos(store: Store) -> list[Vivo]:
    """Cada run vivo de verdad, el más reciente por sesión."""
    por_sesion: dict[str, tuple[str, dict[str, Any]]] = {}
    for d in store.list_in("runs", "status", list(ciclo.VIVOS), sin=("steps",)):
        r = d["data"]
        sid = r.get("session")
        if not isinstance(sid, str) or not _proceso_vivo(r):
            continue
        previo = por_sesion.get(sid)
        if previo is None or str(r.get("createdAt") or "") >= str(previo[1].get("createdAt") or ""):
            por_sesion[sid] = (d["id"], r)
    out = []
    for sid, (rid, r) in por_sesion.items():
        s = store.get("sessions", sid)
        out.append((r, s["data"] if s else {}, rid))
    return out


def tareas_con_run(store: Store) -> set[str]:
    """Ids de las tareas sobre las que corre (o espera) algún run vivo de verdad."""
    return {
        str(s["task"])
        for _, s, _ in runs_vivos(store)
        if isinstance(s.get("task"), str) and s["task"]
    }


def latido(t: dict[str, Any]) -> datetime | None:
    """La última señal de vida de una tarea: el latido de su lane, o su última edición."""
    lane: dict[str, Any] = t["lane"] if isinstance(t.get("lane"), dict) else {}
    for campo in (lane.get("beatAt"), t.get("updatedAt"), t.get("startedAt")):
        d = _fecha(campo) if campo else None
        if d is not None:
            return d
    return None


def clasificar(t: dict[str, Any], id_: str, con_run: set[str], ahora: datetime) -> str:
    """`run` (hay un run vivo sobre la tarea), `mano` (sin run, pero su lane latió hace < 2 h:
    una sesión a mano) o `sin` («sin proceso»)."""
    if id_ in con_run:
        return "run"
    d = latido(t)
    return "mano" if d is not None and ahora - d < ACTIVO else "sin"


def sin_proceso(
    store: Store, ahora: datetime, con_run: set[str] | None = None
) -> list[dict[str, Any]]:
    """Las tareas de la IA en `running` que ni tienen run ni latido reciente, de la que más hace que
    se paró a la que menos. Una epic abierta sin lane no es trabajo de nadie (lo son sus hijas) y lo
    de la persona no es de la IA: ninguna entra."""
    vivas = tareas_con_run(store) if con_run is None else con_run
    out: list[dict[str, Any]] = []
    fuera = proyectos.quitados_del_tablero(store)
    for d in store.list("tasks"):
        t = d["data"]
        if t.get("status") != "running" or str(t.get("scope")) in fuera:
            continue
        lane = t["lane"] if isinstance(t.get("lane"), dict) else {}
        por = lane.get("by") if isinstance(lane.get("by"), str) else ""
        owner = t.get("owner") if isinstance(t.get("owner"), str) and t.get("owner") else "yo"
        if t.get("kind") == "plan-epic" and not por:
            continue
        if owner == "yo" or por == "yo":
            continue
        if clasificar(t, d["id"], vivas, ahora) != "sin":
            continue
        desde = latido(t)
        out.append(
            {
                "id": d["id"],
                "s": str(t.get("scope") or ""),
                "titulo": str(t.get("title") or d["id"]),
                "quien": por or owner,
                "reclamada": str(t.get("startedAt") or ""),
                "senal": iso(desde) if desde else None,
                "minutos": int((ahora - desde).total_seconds() // 60) if desde else None,
            }
        )
    out.sort(key=lambda x: (x["senal"] or "", x["id"]))
    return out


def _a_mano(store: Store, ahora: datetime, con_run: set[str]) -> list[dict[str, Any]]:
    """Tareas de una sesión abierta aparte (sin run de la app, con latido reciente). Un lane con
    `bandejaSession` es de una conversación de la app (o de sus ayudantes): esa ya cuenta por su
    run, y sin run no está trabajando. Una entregada tampoco."""
    out: list[dict[str, Any]] = []
    fuera = proyectos.quitados_del_tablero(store)
    for d in store.list("tasks"):
        t = d["data"]
        lane = t["lane"] if isinstance(t.get("lane"), dict) else {}
        por = str(lane.get("by") or "")
        if (
            t.get("status") != "running"
            or not lane
            or d["id"] in con_run
            or str(t.get("scope")) in fuera
        ):
            continue
        if lane.get("bandejaSession") or lane.get("entregada") or "yo" in (por, t.get("owner")):
            continue
        if t.get("kind") == "plan-epic" and not por:
            continue
        if clasificar(t, d["id"], con_run, ahora) == "mano":
            out.append(
                {"id": d["id"], "quien": por or str(t.get("owner") or ""), "s": t.get("scope")}
            )
    return out


def _persona_de_sesion(sesion: dict[str, Any], persona: Persona) -> str:
    return persona(str(sesion.get("owner") or sesion.get("agent") or ""))


def totales(store: Store, ahora: datetime, persona: Persona) -> dict[str, int]:
    """La cifra de «tareas en marcha»: una por conversación con un run vivo, tenga o no tarea, más
    las tareas de sesiones a mano. Los ayudantes no suman y dos conversaciones sobre la misma tarea
    cuentan una."""
    docs = runs_vivos(store)
    con_run = {str(s["task"]) for _, s, _ in docs if s.get("task")}
    mano = _a_mano(store, ahora, con_run)
    personas = {_persona_de_sesion(s, persona) for _, s, _ in docs}
    personas |= {persona(x["quien"]) for x in mano}
    empresas = {str(s["scope"]) for _, s, _ in docs if s.get("scope")}
    empresas |= {str(x["s"]) for x in mano if x["s"]}
    return {
        "tareas": len({str(s.get("task") or r.get("session")) for r, s, _ in docs}) + len(mano),
        "personas": len(personas),
        "empresas": len(empresas),
    }


def ids_en_marcha(store: Store, ahora: datetime) -> set[str]:
    """Las tareas que entran en la cifra de «en marcha»: con un run vivo o en una sesión a mano."""
    con_run = tareas_con_run(store)
    return con_run | {str(x["id"]) for x in _a_mano(store, ahora, con_run)}


def en_marcha_por_proyecto(store: Store, ahora: datetime) -> dict[str, int]:
    """La cifra de `totales` repartida por proyecto ("" si la conversación no es de ninguno)."""
    docs = runs_vivos(store)
    mano = _a_mano(store, ahora, {str(s["task"]) for _, s, _ in docs if s.get("task")})
    unidades = {
        str(s.get("task") or r.get("session")): str(s.get("scope") or "") for r, s, _ in docs
    }
    out: dict[str, int] = {}
    for scope in [*unidades.values(), *(str(x["s"] or "") for x in mano)]:
        out[scope] = out.get(scope, 0) + 1
    return out


def _ayudantes(runner: Any, sid: str, n_sesion: int) -> list[dict[str, Any]]:
    """Los ayudantes en marcha del run: el detalle (si el servidor lo tiene en memoria) y, si solo
    se sabe cuántos hay (servidor reiniciado), huecos sin detalle hasta completar ese número."""
    detalle: list[dict[str, Any]] = []
    leer: Callable[[str], list[dict[str, Any]]] | None = getattr(runner, "subagentes_vivos", None)
    if leer is not None:
        detalle = leer(sid)
    return detalle + [{"tipo": "subagente", "descripcion": ""}] * max(n_sesion - len(detalle), 0)


def vista(
    store: Store,
    ahora: datetime,
    *,
    persona: Persona,
    runner: Any = None,
    por_que: Callable[[int, set[str]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Lo que pinta «Trabajando ahora»: una fila por run vivo, las tareas sin proceso y `lanzador`
    (`por_que(filas, tareas con fila)`: su `motivo` dice por qué no hay más en marcha)."""
    filas: list[dict[str, Any]] = []
    for run, sesion, rid in runs_vivos(store):
        tarea_id = sesion.get("task") if isinstance(sesion.get("task"), str) else None
        tdoc = store.get("tasks", tarea_id) if tarea_id else None
        ult = _ultima_actividad(run, sesion)
        n_sub: int = sesion["subagentes"] if isinstance(sesion.get("subagentes"), int) else 0
        empezo = _fecha(run.get("startedAt") or run.get("createdAt"))
        filas.append(
            {
                "run": rid,
                "session": run.get("session"),
                "estado": run.get("status"),
                "s": str(sesion.get("scope") or ""),
                "owner": str(sesion.get("owner") or ""),
                "persona": _persona_de_sesion(sesion, persona),
                "task": tarea_id,
                "titulo": str(
                    (tdoc["data"].get("title") if tdoc else None)
                    or sesion.get("title")
                    or tarea_id
                    or i18n.t("Conversación")
                ),
                "modelo": str(run.get("modelo") or sesion.get("model") or ""),
                "lanzador": bool(sesion.get("launcher")),
                "desde": iso(empezo) if empezo else None,
                "ultima": iso(ult) if ult else None,
                "minutos": max(0, int((ahora - ult).total_seconds() // 60)) if ult else None,
                "subagentes": _ayudantes(runner, str(run.get("session")), n_sub),
            }
        )
    filas.sort(key=lambda f: (f["minutos"] if f["minutos"] is not None else 10**9, f["run"]))
    con_run = {f["task"] for f in filas if f["task"]}
    return {
        "at": iso(ahora),
        "runs": filas,
        "totales": totales(store, ahora, persona),
        "sinProceso": sin_proceso(store, ahora, con_run),
        "lanzador": por_que(len(filas), con_run) if por_que else {"motivo": None},
    }


# --- lo que espera a la persona ------------------------------------------------------------------


def _desde(t: dict[str, Any]) -> str:
    """Desde cuándo espera: la hora de la pregunta, el último cambio de estado o la creación."""
    q = t.get("question")
    if isinstance(q, dict) and isinstance(q.get("at"), str) and q["at"]:
        return str(q["at"])
    tl = t.get("timeline")
    if isinstance(tl, list) and tl and isinstance(tl[-1], dict) and tl[-1].get("at"):
        return str(tl[-1]["at"])
    return str(t.get("createdAt") or "")


def _espera_a_otra(
    t: dict[str, Any], id_: str, abiertas: set[str], todas: dict[str, dict[str, Any]]
) -> bool:
    """Solo `pending` y `frontier` dependen de sus bloqueos (con alguno abierto esperan a otra
    tarea; con todos hechos están listas, aunque sigan en `pending`); `pending` sin bloqueos es un
    «después de». El resto de estados cuenta tal cual."""
    st = estado(t)
    if st not in ("pending", "frontier"):
        return False
    raw = t.get("blockedBy")
    bloq: list[Any] = raw if isinstance(raw, list) else []
    if any(b != id_ and b in abiertas and bloquea_a_otras(todas.get(b)) for b in bloq):
        return True
    return st == "pending" and not bloq


def _colgadas(hijos: dict[str, list[str]], raiz: str) -> set[str]:
    """Las que cuelgan de `raiz`, directa o indirectamente."""
    vistas: set[str] = set()
    pila = list(hijos.get(raiz, []))
    while pila:
        i = pila.pop()
        if i not in vistas and i != raiz:
            vistas.add(i)
            pila.extend(hijos.get(i, []))
    return vistas


def recordatorio_llegado(t: dict[str, Any], ahora: datetime) -> bool:
    return recordatorios.llegado(t, ahora)


def humanas(
    store: Store,
    ahora: datetime,
    *,
    toca: Callable[[dict[str, Any], datetime], bool] = recordatorio_llegado,
    tambien: Collection[str] = (),
) -> dict[str, Any]:
    """Lo que espera a la persona (owner «yo» o una pregunta suya abierta), listo para hacerse
    ahora, con cuánto trabajo de IA frena cada cosa y desde cuándo espera. Orden: prioridad (1
    primero; sin prioridad, al final), luego lo que más trabajo de IA bloquea, luego la que más
    lleva esperando.

    `bloquea` = tareas de IA abiertas, que correrían (no pausadas), que dependen de ella por
    `blockedBy` directa o indirectamente; si la tarea es de la IA y espera su respuesta, cuenta
    también ella misma. `toca(tarea, ahora)`: si un recordatorio ya la espera. `tambien`: proyectos
    que cuentan aunque estén fuera del foco (los de las tareas automáticas).
    """
    en_foco = foco(store) | set(tambien)
    scopes: dict[str, dict[str, Any]] = {d["id"]: d["data"] for d in store.list("scopes")}
    docs = store.list("tasks")
    tareas = {d["id"]: d["data"] for d in docs}
    versiones = {d["id"]: d["version"] for d in docs}
    no_hechas = {i for i, t in tareas.items() if estado(t) != "done"}
    abiertas = {i for i in no_hechas if estado(tareas[i]) != "cancelled"}
    hijos: dict[str, list[str]] = {}  # bloqueante → tareas abiertas que la esperan
    for i in abiertas:
        b = tareas[i].get("blockedBy")
        for x in b if isinstance(b, list) else []:
            if isinstance(x, str) and x != i and x in abiertas and bloquea_a_otras(tareas.get(x)):
                hijos.setdefault(x, []).append(i)

    def trabajo_ia(i: str) -> bool:
        t = tareas[i]
        return es_ia(t) and not espera_al_usuario(t) and not pausada(t, scopes, en_foco)

    unicas: set[str] = set()  # cada tarea de IA frenada, una sola vez, entre todas las filas

    ahora_s = iso(ahora)
    out: list[dict[str, Any]] = []
    for i in sorted(abiertas):
        t = tareas[i]
        pregunta = espera_al_usuario(t)
        owner = t.get("owner") if isinstance(t.get("owner"), str) and t.get("owner") else "yo"
        if owner != "yo" and not pregunta:
            continue
        if pausada(t, scopes, en_foco) or str(t.get("snoozeUntil") or "") > ahora_s:
            continue
        if not pregunta and _espera_a_otra(t, i, no_hechas, tareas):
            continue  # espera a otra tarea abierta, no a la persona: aún no es suya
        if t.get("kind") == "plan-epic":
            continue
        if es_recordatorio(t) and not toca(t, ahora):
            continue  # un recordatorio no espera a la persona hasta su fecha
        desde = _desde(t)
        try:
            dias = (
                max(0, (ahora - datetime.fromisoformat(desde.replace("Z", "+00:00"))).days)
                if desde
                else 0
            )
        except (ValueError, TypeError):
            dias, desde = 0, ""
        p = t.get("priority")
        cuelgan = _colgadas(hijos, i)
        propias = {x for x in cuelgan if trabajo_ia(x)}
        propia = pregunta and es_ia(t) and not pausada(t, scopes, en_foco)
        unicas |= propias | ({i} if propia else set())
        out.append(
            {
                "id": i,
                "s": str(t.get("scope") or ""),
                "titulo": str(t.get("title") or i),
                "prioridad": p if type(p) is int and 1 <= p <= 4 else None,
                "bloquea": len(propias) + (1 if propia else 0),
                # Para cancelarla: las que la esperan y las que cuelgan de ellas.
                "dependen": len(set(hijos.get(i, []))),
                "cascada": len(cuelgan),
                "pregunta": pregunta,
                "desde": desde,
                "dias": dias,
                "version": versiones[i],
            }
        )
    out.sort(
        key=lambda x: (x["prioridad"] or 9, -x["bloquea"], x["desde"] or "9", natural(x["id"]))
    )
    return {"at": ahora_s, "t": out, "frenan_total": len(unicas)}
