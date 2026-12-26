"""Rutas del asesor. La vista es `web/asesor.js`.

- `GET /api/asesor`: si hay asesor aquí, encendido, modelo, semanal y lo gastado esta semana.
- `PUT /api/asesor`: `{encendido?, semanal?, modelo?}`; devuelve lo mismo que el GET.
- `POST /api/asesor/abrir`: `{session}`, su conversación (la crea si no existe).
- `POST /api/asesor/propuesta`: `{bloque, accion: ver|aceptar|descartar, visto?}`:
  cómo pintar la tarjeta.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import asesor, i18n
from bandeja.extensiones import ErrorHttp, Nucleo

Handler = Callable[[Request], Awaitable[Response]]


def rutas(nucleo: Nucleo) -> list[Route]:
    protegido, leer_json, ahora = nucleo.protegido, nucleo.leer_json, nucleo.ahora
    assert protegido and leer_json and ahora, "Nucleo sin ayudas de rutas"

    def solo_si_lo_hay() -> None:
        if not asesor.disponible(nucleo.registro):
            detalle = i18n.t("Otra extensión lanza las tareas: su asesor es el suyo.")
            raise ErrorHttp(409, {"error": "no disponible", "detalle": detalle})

    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(asesor.vista(nucleo, ahora()))

    @protegido(True)
    async def poner(request: Request) -> Response:
        solo_si_lo_hay()
        asesor.guardar(nucleo.store, await leer_json(request))
        return JSONResponse(asesor.vista(nucleo, ahora()))

    @protegido(True)
    async def abrir(request: Request) -> Response:
        solo_si_lo_hay()
        return JSONResponse({"session": asesor.abrir(nucleo, ahora())})

    @protegido(True)
    async def propuesta(request: Request) -> Response:
        solo_si_lo_hay()
        body = await leer_json(request)
        bloque, accion = body.get("bloque"), body.get("accion")
        if not isinstance(bloque, str) or not isinstance(accion, str):
            raise ValueError(i18n.t("No es una propuesta que se pueda aplicar."))
        visto = body.get("visto")
        r = asesor.propuesta(
            nucleo.store,
            nucleo.cfg,
            bloque,
            accion,
            ahora(),
            visto if isinstance(visto, str) else None,
        )
        return JSONResponse(r)

    return [
        Route("/api/asesor", ver),
        Route("/api/asesor", poner, methods=["PUT"]),
        Route("/api/asesor/abrir", abrir, methods=["POST"]),
        Route("/api/asesor/propuesta", propuesta, methods=["POST"]),
    ]
