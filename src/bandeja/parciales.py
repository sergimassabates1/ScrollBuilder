"""Lo ya contestado de una consulta con varias preguntas, mientras faltan las demás.

En el Feed cada pregunta es una publicación, pero Claude las hizo en una sola llamada y espera una
sola respuesta. Lo contestado se guarda aquí, en el equipo, y la web lo manda todo junto al
contestar la última: así no se pierde al recargar y se ve igual en el móvil y en el ordenador.

`POST /api/mazo/parcial` `{sesion, tool, k, respuesta, adjuntos?}` guarda la respuesta de la
pregunta `k` (`respuesta: null` la quita: es el «Deshacer»). `/api/bandeja` lo trae todo en
`parciales`: `{tool: {"<k>": {header, elegidas, otra, nota, adjuntos}}}`.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import i18n
from bandeja.esperas import ids_pendientes, origen_de, paso_de_pregunta
from bandeja.extensiones import Nucleo
from bandeja.store import Store

COLECCION = "respuestas_parciales"  # una por consulta (el id de la llamada, resumido)
OPCIONES_MAX = 4
ELEGIDA_MAX = 500
HEADER_MAX = 40
ADJUNTOS_MAX = 20


def _id(tool: str) -> str:
    return hashlib.sha256(tool.encode()).hexdigest()[:32]


def leer(store: Store, tool: str) -> dict[str, Any]:
    """`{"<k>": respuesta}` de lo ya contestado de esa consulta."""
    doc = store.get(COLECCION, _id(tool))
    return dict(doc["data"].get("respuestas") or {}) if doc else {}


def _validar(r: Any, adjuntos: Any) -> dict[str, Any]:
    elegidas = r.get("elegidas") if isinstance(r, dict) else None
    if not isinstance(elegidas, list) or len(elegidas) > OPCIONES_MAX:
        raise ValueError(i18n.t("cada respuesta lleva `elegidas`, una lista de hasta 4 opciones"))
    campos = [r.get("header") or "", r.get("otra") or "", r.get("nota") or "", *elegidas]
    ids = adjuntos or []
    if (
        not all(isinstance(c, str) for c in campos)
        or not isinstance(ids, list)
        or len(ids) > ADJUNTOS_MAX
        or not all(isinstance(a, str) and len(a) <= 100 for a in ids)
    ):
        raise ValueError(i18n.t("las respuestas son textos"))
    return {
        "header": campos[0][:HEADER_MAX],
        "elegidas": [e[:ELEGIDA_MAX] for e in elegidas],
        "otra": campos[1],
        "nota": campos[2],
        "adjuntos": ids,
    }


def _viva(store: Store, sesion: str, tool: str) -> int:
    """Cuántas preguntas tiene esa consulta; 0 si ya no espera respuesta."""
    doc = store.get("sessions", sesion)
    pend = doc["data"].get("preguntaPendiente") if doc else None
    if doc is None or tool not in ids_pendientes(pend):
        return 0
    run = store.get("runs", origen_de(pend, tool)[0])
    paso = paso_de_pregunta(doc["data"], run["data"] if run else None, tool)
    return len(paso["pregunta"]) if paso else 0


def guardar(
    store: Store, sesion: Any, tool: Any, k: Any, respuesta: Any, adjuntos: Any = None
) -> dict[str, Any] | None:
    """Guarda (o quita, con `None`) la respuesta de la pregunta `k`. `None` si la consulta ya no
    espera: se contestó entera o se cerró."""
    if not isinstance(sesion, str) or not isinstance(tool, str) or not sesion or not tool:
        raise ValueError(i18n.t("falta la pregunta que se contesta"))
    n = _viva(store, sesion, tool)
    if not n:
        return None
    if isinstance(k, bool) or not isinstance(k, int) or not 0 <= k < n:
        raise ValueError(i18n.t("falta la pregunta que se contesta"))
    nueva = None if respuesta is None else _validar(respuesta, adjuntos)
    clave = _id(tool)
    doc = store.get(COLECCION, clave)
    respuestas = dict(doc["data"].get("respuestas") or {}) if doc else {}
    respuestas.pop(str(k), None)
    if nueva is not None:
        respuestas[str(k)] = nueva
    if respuestas:
        datos = {"sesion": sesion, "tool": tool, "respuestas": respuestas}
        store.set(COLECCION, clave, datos, doc["version"] if doc else None)
    elif doc:
        store.delete(COLECCION, clave, doc["version"])
    return respuestas


async def limpiar(n: Nucleo, _ahora: datetime) -> bool:
    """Trabajo de cada hora: olvida lo guardado de las consultas que ya no esperan respuesta."""
    store, borradas = n.store, 0
    for d in store.list(COLECCION):
        if not _viva(store, str(d["data"].get("sesion")), str(d["data"].get("tool"))):
            store.delete(COLECCION, d["id"], d["version"])
            borradas += 1
    return borradas > 0


def todas(store: Store) -> dict[str, Any]:
    """`{tool: {"<k>": respuesta}}`: lo que va en `/api/bandeja`."""
    return {d["data"]["tool"]: d["data"]["respuestas"] for d in store.list(COLECCION)}


def rutas(n: Nucleo) -> list[BaseRoute]:
    assert n.protegido and n.leer_json
    store, leer_json = n.store, n.leer_json

    @n.protegido(True)
    async def parcial(request: Request) -> Response:
        b = await leer_json(request)
        hechas = guardar(
            store,
            b.get("sesion"),
            b.get("tool"),
            b.get("k"),
            b.get("respuesta"),
            b.get("adjuntos"),
        )
        if hechas is None:
            return JSONResponse(
                {"error": "respondida", "detalle": i18n.t("esa pregunta ya tiene respuesta")},
                status_code=409,
            )
        return JSONResponse({"respuestas": hechas})

    return [Route("/api/mazo/parcial", parcial, methods=["POST"])]
