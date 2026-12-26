"""Rutas del mazo de la bandeja: apartar tarjetas sin tocar el modelo del tablero.

- `GET|PUT /api/mazo/preferencias`: lo que la persona dijo de cómo hablarle y qué tipos de carta no
  quiere ver en el Feed (`mazo_preferencias`). Responde también en `/api/decisor/preferencias`, la
  ruta de antes, para las pestañas abiertas con la web anterior.
- `POST /api/mazo/descartar` `{key}`: la tarjeta ya no aplica y no vuelve al mazo.
- `POST /api/mazo/restaurar` `{key}`: deshacer (descartada o pospuesta); idempotente.
- `POST /api/mazo/posponer` `{key, hasta}`: «más tarde» de una pregunta de conversación o una
  imagen; las tareas se posponen con `/api/tareas/{id}/posponer`.
- `POST /api/mazo/registrar` `{key, sesion, respuesta, titulo}`: un aviso de conversación que
  El usuario contesta con «visto» o aparta: se apunta en `mazo_registros` y sale del mazo, sin
  mensaje
  a la conversación (no es una decisión que active nada).
- `POST /api/mazo/vista` `{vista, accion, gesto?, key?, tipo?}`: desde qué vista resolvió el
  usuario una
  carta. La voz lo apunta ella misma en el servidor.
- `POST /api/tareas/{id}/devolver` `{if_version}`: una pregunta mal planteada vuelve al equipo,
  sin contar como decisión del usuario.
- `POST /api/tareas/{id}/descartar` `{if_version}`: lo mismo, con la nota «ya no aplica»: la
  pregunta descartada no queda colgada a nombre del usuario (frenaría al lanzador).

La `key` la da la propia bandeja en cada tarjeta: `t:<tarea>@<desde>`, `c:<pregunta>` o
`v:<imagen>`.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import bandeja, mazo_preferencias, mazo_vistas, sesiones
from bandeja.store import Store

Handler = Callable[[Request], Awaitable[Response]]


def _instante(valor: str) -> datetime:
    dt = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def rutas(
    store: Store,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
    version: Callable[[dict[str, Any]], int],
    ahora: Callable[[], datetime],
    owner_de: Callable[[str], str],
) -> list[Route]:
    @protegido(False)
    async def ver_preferencias(_request: Request) -> Response:
        return JSONResponse(mazo_preferencias.leer(store))

    @protegido(True)
    async def cambiar_preferencias(request: Request) -> Response:
        body = await leer_json(request)
        return JSONResponse(mazo_preferencias.guardar(store, body, ahora=ahora()))

    @protegido(True)
    async def descartar(request: Request) -> Response:
        body = await leer_json(request)
        return JSONResponse(bandeja.descartar(store, body.get("key"), ahora=ahora()))

    @protegido(True)
    async def restaurar(request: Request) -> Response:
        body = await leer_json(request)
        return JSONResponse({"ok": True, "quitada": bandeja.restaurar(store, body.get("key"))})

    @protegido(True)
    async def posponer(request: Request) -> Response:
        body = await leer_json(request)
        hasta = _instante(str(body.get("hasta") or ""))
        return JSONResponse(
            bandeja.posponer_mazo(store, body.get("key"), hasta=hasta, ahora=ahora())
        )

    @protegido(True)
    async def registrar(request: Request) -> Response:
        body = await leer_json(request)
        doc = bandeja.registrar(
            store,
            body.get("key"),
            sesion=body.get("sesion"),
            respuesta=body.get("respuesta"),
            titulo=str(body.get("titulo") or ""),
            ahora=ahora(),
        )
        sesiones.cerrar_pregunta(store, str(body["sesion"]), str(body["key"])[2:])
        return JSONResponse(doc)

    @protegido(True)
    async def vista(request: Request) -> Response:
        body = await leer_json(request)
        try:
            doc = mazo_vistas.apuntar(
                store,
                vista=body.get("vista"),
                accion=body.get("accion"),
                gesto=body.get("gesto"),
                key=body.get("key"),
                tipo=body.get("tipo"),
                ahora=ahora(),
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return JSONResponse(doc)

    @protegido(True)
    async def devolver(request: Request) -> Response:
        body = await leer_json(request)
        doc = bandeja.devolver(
            store,
            request.path_params["id"],
            if_version=version(body),
            ahora=ahora(),
            owner_de=owner_de,
        )
        return JSONResponse(doc)

    @protegido(True)
    async def descartar_tarea(request: Request) -> Response:
        body = await leer_json(request)
        doc = bandeja.descartar_tarea(
            store,
            request.path_params["id"],
            if_version=version(body),
            ahora=ahora(),
            owner_de=owner_de,
        )
        return JSONResponse(doc)

    preferencias = [
        r
        for ruta in ("/api/mazo/preferencias", "/api/decisor/preferencias")
        for r in (Route(ruta, ver_preferencias), Route(ruta, cambiar_preferencias, methods=["PUT"]))
    ]
    return [
        *preferencias,
        Route("/api/tareas/{id}/descartar", descartar_tarea, methods=["POST"]),
        Route("/api/mazo/descartar", descartar, methods=["POST"]),
        Route("/api/mazo/restaurar", restaurar, methods=["POST"]),
        Route("/api/mazo/posponer", posponer, methods=["POST"]),
        Route("/api/mazo/registrar", registrar, methods=["POST"]),
        Route("/api/mazo/vista", vista, methods=["POST"]),
        Route("/api/tareas/{id}/devolver", devolver, methods=["POST"]),
    ]
