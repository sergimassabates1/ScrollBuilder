"""Rutas de Ajustes: «Tareas automáticas». La vista es `web/ajustes-automaticas.js`.

- `GET /api/automaticas`: `automaticas.resumen`; con otro lanzador, solo `{disponible: false}`.
- `PUT /api/automaticas`: `{if_version, proyectos, aLaVez, limite, repartir?}`; devuelve lo mismo
  que el GET.
- `POST /api/tareas/{id}/quien`: `{if_version, claude}`, «Que la haga Claude» o «La hago yo» en la
  ficha; devuelve la tarea.
- `GET /api/tareas/{id}/quien`: `{pausa, suelta}` (`automaticas.salidas`), para la ficha.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import automaticas, i18n
from bandeja.extensiones import ErrorHttp, Nucleo

Handler = Callable[[Request], Awaitable[Response]]


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.leer_json and nucleo.version and nucleo.ahora
    assert nucleo.registro is not None
    protegido, leer_json, version = nucleo.protegido, nucleo.leer_json, nucleo.version
    ahora, registro = nucleo.ahora, nucleo.registro

    async def vista() -> dict[str, Any]:
        if registro.lanza_tareas():
            return {"disponible": False}
        return await asyncio.to_thread(automaticas.resumen, nucleo, ahora())  # lee el tablero

    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(await vista())

    def solo_sin_otro_lanzador() -> None:
        if registro.lanza_tareas():
            raise ErrorHttp(
                403,
                {
                    "error": "no disponible",
                    "detalle": i18n.t("En esta instalación las tareas ya las lanza una extensión."),
                },
            )

    @protegido(False)
    async def salidas(request: Request) -> Response:
        if registro.lanza_tareas():
            return JSONResponse({"pausa": False, "suelta": False})
        tid = request.path_params["id"]
        libre = await asyncio.to_thread(automaticas.salidas, nucleo.store, nucleo.cfg, tid)
        return JSONResponse(libre)

    @protegido(True)
    async def quien(request: Request) -> Response:
        solo_sin_otro_lanzador()
        body = await leer_json(request)
        if not isinstance(claude := body.get("claude"), bool):
            raise ValueError("claude: sí o no")
        try:
            doc = automaticas.cambiar_de_manos(
                nucleo.store,
                nucleo.cfg,
                request.path_params["id"],
                claude=claude,
                if_version=version(body),
                ahora=ahora(),
            )
        except automaticas.NoSePuede as exc:
            raise ErrorHttp(409, {"error": "no se puede", "detalle": str(exc)}) from None
        return JSONResponse(doc)

    @protegido(True)
    async def poner(request: Request) -> Response:
        solo_sin_otro_lanzador()
        body = await leer_json(request)
        automaticas.guardar(
            nucleo.store,
            proyectos=body.get("proyectos"),
            a_la_vez=body.get("aLaVez"),
            limite=body.get("limite"),
            repartir=body.get("repartir"),
            if_version=version(body),
            conocidos=nucleo.cfg.scopes,
        )
        return JSONResponse(await vista())

    return [
        Route("/api/automaticas", ver),
        Route("/api/automaticas", poner, methods=["PUT"]),
        Route("/api/tareas/{id}/quien", salidas),
        Route("/api/tareas/{id}/quien", quien, methods=["POST"]),
    ]
