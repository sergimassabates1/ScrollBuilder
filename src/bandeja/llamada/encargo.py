"""Encargar desde la llamada, con resultado.

Un encargo por voz no es solo una conversación suelta: es una **tarea del tablero** que la persona
pidió (`source: "<quien>:voz"`, con la etiqueta `llamada:<id>` para saber de qué llamada salió) y
una conversación del agente enlazada a ella (la misma que abre «Hablar de esta tarea»). El `source`
sale de `AporteLlamada.fuente_voz` (por defecto «usuario:voz»): una instalación con datos de antes
pone el suyo y no migra nada. Lo que una extensión haga con el encargo cuando se cierra (cartas de
«Resultado», métricas) es suyo.

Los **segundos de llamada hablando del encargo** se guardan aparte, en `voz_encargos/<tarea>`, y no
dentro de la tarea: el modelo de datos del tablero no cambia. Quien mida minutos los suma:

- el brief (desde que la persona empieza a hablar del encargo hasta que la voz lo encarga) y todo lo
  que se habla antes de la primera entrega van a «antes»;
- lo que se habla después de la primera entrega (llamando desde la conversación del encargo para
  corregirlo) va a «después».
"""

from __future__ import annotations

import contextlib
import logging
import re
from datetime import datetime
from typing import Any

from bandeja import areas, bandeja, i18n, sesiones
from bandeja.linea import entrada, iso
from bandeja.llamada.ganchos import FUENTE_VOZ_POR_DEFECTO
from bandeja.store import Doc, Store, VersionConflict

log = logging.getLogger(__name__)

COLECCION_VOZ = "voz_encargos"  # segundos de llamada por encargo (no es el modelo de `tasks`)
TOPE_VOZ_S = 900  # un tramo de llamada cuenta como mucho 15 min

PERSONAS = ("cos", "cto", "cpo", "cmo", "cfo", "clo", "coo", "cdo")
PREFIJO_POR_DEFECTO = "VOZ"
TITULO_MAX = 120
TEXTO_MAX = 8000
_ID_LLAMADA = re.compile(r"[A-Za-z0-9._:#-]{1,80}")


class SinProyecto(ValueError):
    """El proyecto no existe en el núcleo."""


def _segundos(valor: Any) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int | float) or valor != valor:
        return 0
    return int(min(max(valor, 0), TOPE_VOZ_S))


def _titulo(encargo: str, titulo: Any) -> str:
    t = " ".join(str(titulo or encargo).split())
    return t if len(t) <= TITULO_MAX else t[: TITULO_MAX - 1] + "…"


def siguiente_id(store: Store, prefijo: str) -> str:
    n = [
        int(m.group(1))
        for d in store.list("tasks")
        if (m := re.fullmatch(rf"{re.escape(prefijo)}-(\d+)", d["id"]))
    ]
    return f"{prefijo}-{max(n, default=0) + 1}"


def prefijo_de(store: Store, scope: str) -> str:
    doc = store.get("scopes", scope)
    p = str(doc["data"].get("prefix") or "") if doc else ""
    return p if re.fullmatch(r"[A-Z][A-Z0-9]*", p) else PREFIJO_POR_DEFECTO


def _llamada(valor: Any) -> str:
    return valor if isinstance(valor, str) and _ID_LLAMADA.fullmatch(valor) else ""


def anotar_tramo(
    store: Store, tarea: str, llamada: str, segundos: int, ahora: datetime, *, brief: bool = False
) -> None:
    """Suma un tramo de llamada hablando de `tarea` (`voz_encargos/<tarea>`), con su hora."""
    s = _segundos(segundos)
    if s <= 0:
        return
    tramo = {"at": iso(ahora), "s": s, "llamada": llamada, **({"brief": True} if brief else {})}
    for _ in range(5):
        doc = store.get(COLECCION_VOZ, tarea)
        try:
            if doc is None:
                store.set(COLECCION_VOZ, tarea, {"tarea": tarea, "tramos": [tramo]}, None)
            else:
                tramos = [*doc["data"].get("tramos", []), tramo][-200:]
                store.update(COLECCION_VOZ, tarea, {"tramos": tramos}, doc["version"])
            return
        except VersionConflict:
            continue
    raise RuntimeError(f"{tarea}: no pude apuntar los segundos de la llamada")


def _de_quien(fuente: str) -> str:
    """«ana:voz» -> «ana»: lo que tienen en común los `source` de quien encarga."""
    return fuente.split(":", 1)[0]


def tarea_de_encargo(store: Store, sesion: str, fuente: str = FUENTE_VOZ_POR_DEFECTO) -> str | None:
    """La tarea del encargo por voz a la que pertenece una conversación (una tarea cuyo `source`
    empieza por el «quien» de `fuente`: «usuario» para «usuario:voz»), o `None` si la conversación
    no es la de un encargo. `KeyError` si no existe."""
    doc = store.get("sessions", sesion)
    if doc is None:
        raise KeyError(sesion)
    tarea = doc["data"].get("task")
    t = store.get("tasks", str(tarea)) if tarea else None
    if t is None or not str(t["data"].get("source") or "").startswith(_de_quien(fuente)):
        return None
    return str(tarea)


def anotar_en_sesion(
    store: Store,
    sesion: str,
    llamada: str,
    segundos: Any,
    ahora: datetime,
    fuente: str = FUENTE_VOZ_POR_DEFECTO,
) -> dict[str, Any]:
    """Los segundos hablando de lo que se escribe en una conversación existente: si es la de un
    encargo, cuentan para ese encargo (después de su primera entrega, a «después»). `{tarea: None}`
    si la conversación no es de un encargo (y entonces la voz crea un encargo nuevo)."""
    tarea = tarea_de_encargo(store, sesion, fuente)
    if tarea is None:
        return {"tarea": None, "segundos": 0}
    anotar_tramo(store, tarea, _llamada(llamada), _segundos(segundos), ahora)
    return {"tarea": tarea, "segundos": _segundos(segundos)}


def _cancelar(store: Store, tarea: str, ahora: datetime) -> None:
    doc = store.get("tasks", tarea)
    if doc is None:
        return
    at = iso(ahora)
    t = doc["data"]
    with contextlib.suppress(VersionConflict):
        store.update(
            "tasks",
            tarea,
            {
                "status": "cancelled",
                "updatedAt": at,
                "timeline": [*(t.get("timeline") or []), entrada(at, "cancelled", "voz")],
                "lastAction": {"at": at, "by": "voz", "summary": "No se pudo lanzar al agente"},
            },
            doc["version"],
        )


def _como_nacio(doc: Doc) -> bool:
    """La tarea de un encargo por voz que nadie ha vuelto a escribir. Los datos pueden venir de
    cualquier mano (`bandeja tablero update`): se mira el tipo antes de usarlos."""
    t = doc["data"]
    etiquetas, historial, ultima = t.get("labels"), t.get("timeline"), t.get("lastAction")
    return (
        doc["version"] == 1
        and isinstance(etiquetas, list)
        and "Voz" in etiquetas
        and isinstance(historial, list)
        and len(historial) == 1
        and isinstance(historial[0], dict)
        and historial[0].get("by") == "voz"
        and isinstance(ultima, dict)
        and ultima.get("by") == "voz"
        and not t.get("lane")
        and not t.get("deliverable")
    )


def soltar_sin_agente(store: Store, ahora: datetime) -> list[str]:
    """Al arrancar: un apagón entre crear la tarea de un encargo y guardar su run la deja en
    `running` sin nadie que la haga. La que sigue tal cual nació, sin conversación empezada ni
    ningún run, queda libre (`frontier`), la misma tarea: otro la toma y no se crea otra.
    Devuelve sus ids. Una tarea que falla se apunta en el registro y no para a las demás."""
    cortadas: dict[str, Doc] = {}
    for doc in store.query("tasks", [("status", "==", "running")]):
        try:
            if _como_nacio(doc):
                cortadas[doc["id"]] = doc
        except Exception:
            log.exception("%s: no se pudo mirar si su encargo se cortó", doc["id"])
    if not cortadas:
        return []
    # De una vez para todas: los runs son miles y no se recorren una vez por encargo.
    con_agente: set[str] = set()
    suyas: dict[str, str] = {}  # conversación → tarea
    for s in store.query("sessions", [("task", "in", list(cortadas))]):
        suyas[s["id"]] = str(s["data"]["task"])
        if s["data"].get("started"):  # empezó aunque su run ya no esté
            con_agente.add(suyas[s["id"]])
    for r in store.query("runs", [], sin=("steps",)):
        con_agente.add(str(r["data"].get("tarea")))
        con_agente.add(suyas.get(str(r["data"].get("session")), ""))
    at = iso(ahora)
    sueltas = []
    for tid, doc in cortadas.items():
        if tid in con_agente:
            continue
        try:
            store.update(
                "tasks",
                tid,
                {
                    "status": "frontier",
                    "updatedAt": at,
                    "timeline": [*doc["data"]["timeline"], entrada(at, "frontier", "reinicio")],
                    "lastAction": {
                        "at": at,
                        "by": "reinicio",
                        "summary": i18n.t(
                            "El encargo se cortó antes de llegar a un agente: queda libre"
                        ),
                    },
                },
                doc["version"],
            )
            sueltas.append(tid)
        except VersionConflict:
            pass  # alguien la ha escrito mientras tanto: ya no está como nació
        except Exception:
            log.exception("%s: no se pudo dejar libre su encargo cortado", tid)
    return sueltas


async def crear_encargo(
    store: Store,
    runner: Any,
    body: dict[str, Any],
    *,
    scopes: Any,
    owner_de: Any,
    nota: str,
    ahora: datetime,
    fuente: str = FUENTE_VOZ_POR_DEFECTO,
    cierre: str = "",
) -> dict[str, Any]:
    """Crea la tarea del encargo y la conversación del agente que la trabaja. Devuelve
    `{tarea, session, run}` (la `session` y el `run` con la forma de `POST /api/sesiones`).
    `fuente` es el `source` de la tarea (`AporteLlamada.fuente_voz`); `cierre`, lo que una
    extensión quiera añadir al final de la descripción (qué pasa al cerrarla el agente)."""
    scope = str(body.get("proyecto") or "")
    if scope not in (scopes or {}):
        raise SinProyecto(f"proyecto desconocido: {scope}")
    encargo = " ".join(str(body.get("encargo") or "").split())
    texto = str(body.get("texto") or encargo).strip()[:TEXTO_MAX]
    if not encargo or not texto:
        raise ValueError("falta el encargo")
    with store.seguidas():  # la voz espera la respuesta: que cueste poco disco
        llamada = _llamada(body.get("llamada"))
        persona = str(body.get("persona") or "").lower()
        owner = f"{scope}-{persona}" if persona in PERSONAS else owner_de(scope)
        area = str(body.get("area") or "").lower()
        if area not in areas.AREAS:  # sin área válida, la de la persona (si la nombró)
            area = areas.AREA_DE_ROL[persona] if persona in PERSONAS else ""
        at = iso(ahora)
        prefijo = prefijo_de(store, scope)
        tid = ""
        for _ in range(5):
            tid = siguiente_id(store, prefijo)
            datos = {
                "scope": scope,
                "title": _titulo(encargo, body.get("titulo")),
                "desc": (
                    f"{encargo}\n\nCuando lo tengas hecho, ciérrala en `done` con su entregable: "
                    f"dice qué es y dónde verlo.{cierre}"
                ),
                "oracle": (
                    "Lo pedido en la llamada (la descripción) está hecho, y el entregable "
                    "dice qué es y dónde verlo, con su evidencia"
                ),
                "owner": owner,
                **({"area": area} if area else {}),
                "kind": "task",
                "priority": 2,
                "labels": ["Voz", *([f"llamada:{llamada}"] if llamada else [])],
                "source": fuente,
                # Va en la misma escritura que la tarea: si esto se corta antes de llegar al
                # agente, lanzarlo desde el aviso le da lo que se dictó (`sin_arrancar`).
                "dictado": texto,
                "createdAt": at,
                "updatedAt": at,
                "status": "running",
                "blockedBy": [],
                "startedAt": at,
                "timeline": [entrada(at, "running", "voz")],
                "lastAction": {
                    "at": at,
                    "by": "voz",
                    "summary": "Encargo por voz" + (f" (llamada {llamada})" if llamada else ""),
                },
            }
            try:
                store.set("tasks", tid, datos, None)
                break
            except VersionConflict:
                tid = ""
        if not tid:
            raise RuntimeError("no pude crear la tarea del encargo")
        anotar_tramo(store, tid, llamada, _segundos(body.get("brief_s")), ahora, brief=True)
        try:
            sid, rid = await bandeja.hablar(store, runner, tid, texto, owner_de=owner_de, nota=nota)
        except Exception:
            _cancelar(store, tid, ahora)  # no se pudo lanzar al agente: la tarea no queda huérfana
            raise
        sesiones.del_usuario(store, sid, ahora)
        run = store.get("runs", rid)
    return {"tarea": tid, "session": store.get("sessions", sid), "run": dict(run) if run else None}
