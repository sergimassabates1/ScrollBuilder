"""API de la telemetría: lo que usa la tarjeta de la primera vez y Ajustes → Privacidad.

- `GET /api/telemetria`: estado, si hay que preguntar y el texto del aviso.
- `GET /api/telemetria/envio`: «ver lo que enviaré» (el JSON exacto del próximo
  envío) y lo ya enviado.
- `POST /api/telemetria/decidir` `{activar: bool}`: sí o no. Sin esta llamada no sale nada.
- `POST /api/telemetria/borrar`: retira el consentimiento y pide el borrado en el servidor.
- `POST /api/telemetria/vista` `{vista}`: cuenta una vista abierta (solo con ella activada).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n
from bandeja.telemetria import Telemetria

Handler = Callable[[Request], Awaitable[Response]]


def rutas(
    tel: Telemetria,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
) -> list[Route]:
    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(tel.resumen))

    @protegido(False)
    async def envio(request: Request) -> Response:
        def _leer() -> dict[str, Any]:
            return {"siguiente": tel.cuerpo_siguiente(), "enviado": tel.ya_enviado()}

        return JSONResponse(await asyncio.to_thread(_leer))

    @protegido(True)
    async def decidir(request: Request) -> Response:
        body = await leer_json(request)
        activar = body.get("activar")
        if not isinstance(activar, bool):
            raise ValueError(i18n.t("falta `activar` (true o false)"))
        if activar:
            await asyncio.to_thread(tel.activar)
            await asyncio.to_thread(tel.enviar)
        else:
            await asyncio.to_thread(tel.rechazar)
        return JSONResponse(await asyncio.to_thread(tel.resumen))

    @protegido(True)
    async def borrar(request: Request) -> Response:
        servidor = await asyncio.to_thread(tel.borrar)
        return JSONResponse({**await asyncio.to_thread(tel.resumen), "servidor": servidor})

    @protegido(True)
    async def vista(request: Request) -> Response:
        body = await leer_json(request)
        nombre = body.get("vista")
        if not isinstance(nombre, str):
            raise ValueError(i18n.t("falta la vista"))
        await asyncio.to_thread(tel.vista, nombre)
        return Response(status_code=204)

    return [
        Route("/api/telemetria", ver),
        Route("/api/telemetria/envio", envio),
        Route("/api/telemetria/decidir", decidir, methods=["POST"]),
        Route("/api/telemetria/borrar", borrar, methods=["POST"]),
        Route("/api/telemetria/vista", vista, methods=["POST"]),
    ]
