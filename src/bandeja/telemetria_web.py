"""API de la telemetría: lo que usa la tarjeta de la primera vez y Ajustes → Privacidad.

- `GET /api/telemetria`: estado, si hay que preguntar y el texto del aviso.
- `GET /api/telemetria/envio`: «ver lo que enviaré» (el JSON exacto del próximo
  envío) y lo ya enviado.
- `POST /api/telemetria/decidir` `{activar: bool}`: sí o no. Sin esta llamada no sale nada.
- `POST /api/telemetria/borrar`: retira el consentimiento y pide el borrado en el servidor.
  `servidor`: `true` confirmado, `false` se reintentará, `null` no había identificador que borrar.
- `POST /api/telemetria/vista` `{vista}`: cuenta una vista abierta (solo con ella activada).
- `POST /api/telemetria/error` `{donde, tipo}`: cuenta un error de la web (`errores.js`), con un
  tope por sesión. Lo que no sea de las listas cerradas cuenta como «otro».
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import errores, i18n
from bandeja.telemetria import Telemetria

Handler = Callable[[Request], Awaitable[Response]]

ERRORES_POR_SESION = 30
_SESIONES_MAX = 100  # sesiones con su cuenta en memoria


def rutas(
    tel: Telemetria,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
) -> list[Route]:
    errores_de: dict[str, int] = {}  # sesión (su token CSRF) -> errores ya contados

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

    @protegido(True)
    async def error(request: Request) -> Response:
        body = await leer_json(request)
        donde, tipo = body.get("donde"), body.get("tipo")
        sesion = request.headers.get("x-csrf", "")
        llevados = errores_de.pop(sesion, 0)
        errores_de[sesion] = llevados + 1
        while len(errores_de) > _SESIONES_MAX:
            del errores_de[next(iter(errores_de))]
        de_la_web = isinstance(donde, str) and (donde.startswith("web:") or donde == "extension")
        if llevados < ERRORES_POR_SESION:
            par = (
                str(donde) if de_la_web else "otro",
                tipo if tipo in errores.TIPOS_JS else "otro",
            )
            with contextlib.suppress(OSError):  # contar un fallo no puede provocar otro
                # Dos errores llegan a menudo a la vez: aquí sí se puede reintentar sin bloquear.
                for _ in range(10):
                    if await asyncio.to_thread(tel.error, *par):
                        break
                    await asyncio.sleep(0.02)
        return Response(status_code=204)

    return [
        Route("/api/telemetria", ver),
        Route("/api/telemetria/envio", envio),
        Route("/api/telemetria/decidir", decidir, methods=["POST"]),
        Route("/api/telemetria/borrar", borrar, methods=["POST"]),
        Route("/api/telemetria/vista", vista, methods=["POST"]),
        Route("/api/telemetria/error", error, methods=["POST"]),
    ]
