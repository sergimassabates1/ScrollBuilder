"""Rutas de las comprobaciones en este equipo (`bandeja.comprobar`). La web es
`web/ajustes-comprobar.js`.

- `GET /api/comprobar?proyecto=<id>`: el último resultado y sus pasos.
- `POST /api/comprobar` y `/api/comprobar/parar` `{proyecto}`.
- `PUT /api/comprobar` `{proyecto, solo}`.

Todas devuelven lo mismo que el GET y piden la sesión de la web (y el CSRF para escribir): correr el
código de un proyecto lo decide la persona, no una conversación. Lo que enciende para que corra solo
vale también para las versiones que guarde Claude, y la pantalla lo dice junto al interruptor.
"""

from __future__ import annotations

import asyncio

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import ci_web, comprobar
from bandeja.extensiones import Nucleo


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.leer_json
    protegido, leer_json = nucleo.protegido, nucleo.leer_json
    cfg = nucleo.cfg

    async def vista(sid: str) -> Response:
        lista = await asyncio.to_thread(ci_web.proyectos, nucleo)
        datos = await asyncio.to_thread(comprobar.de(cfg).vista, sid)
        return JSONResponse({"proyectos": lista, "proyecto": sid, **datos})

    async def pedido(request: Request) -> tuple[str, dict[str, object]]:
        body = await leer_json(request)
        sid = body.get("proyecto")
        if not isinstance(sid, str) or sid not in cfg.scopes:
            raise ValueError("proyecto")
        return sid, body

    @protegido(False)
    async def ver(request: Request) -> Response:
        ids = [p["id"] for p in await asyncio.to_thread(ci_web.proyectos, nucleo)]
        if not ids:
            return JSONResponse({"proyectos": [], "proyecto": None, "resultado": None})
        sid = request.query_params.get("proyecto", "")
        if sid not in ids:
            sid = await asyncio.to_thread(ci_web.por_defecto, nucleo, ids)
        return await vista(sid)

    @protegido(True)
    async def pedir(request: Request) -> Response:
        sid, _ = await pedido(request)
        await asyncio.to_thread(comprobar.de(cfg).pedir, sid)
        return await vista(sid)

    @protegido(True)
    async def parar(request: Request) -> Response:
        sid, _ = await pedido(request)
        await asyncio.to_thread(comprobar.de(cfg).parar, sid)
        return await vista(sid)

    @protegido(True)
    async def poner(request: Request) -> Response:
        sid, body = await pedido(request)
        solo = body.get("solo")
        if not isinstance(solo, bool):
            raise ValueError("solo")
        await asyncio.to_thread(comprobar.de(cfg).poner_solo, sid, solo)
        return await vista(sid)

    return [
        Route("/api/comprobar", ver),
        Route("/api/comprobar", pedir, methods=["POST"]),
        Route("/api/comprobar", poner, methods=["PUT"]),
        Route("/api/comprobar/parar", parar, methods=["POST"]),
    ]
