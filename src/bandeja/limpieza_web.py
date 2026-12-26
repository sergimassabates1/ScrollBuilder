"""Rutas de la limpieza del tablero (`bandeja.limpieza`). La web es `web/limpieza.js`.

- `GET /api/limpieza`: `limpieza.resumen`; con otra limpieza instalada, solo `{disponible: false}`.
- `POST /api/limpieza/aceptar` y `/descartar` `{id, huella}`; `POST /api/limpieza/deshacer` `{id}`.
- `PUT /api/limpieza` `{frecuencia: nunca|diaria|semanal}` y `POST /api/limpieza/revisar` (una
  pasada con Claude ahora).

Todas devuelven lo mismo que el GET y piden la sesión de la web (y el CSRF para escribir): una
conversación de Claude no la tiene, así que no acepta ni enciende nada por aquí.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n, limpieza
from bandeja.extensiones import Nucleo

Handler = Callable[[Request], Awaitable[Response]]


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.leer_json and nucleo.ahora
    assert nucleo.registro is not None
    store, registro = nucleo.store, nucleo.registro
    protegido, leer_json, ahora = nucleo.protegido, nucleo.leer_json, nucleo.ahora

    async def vista(aviso: str | None = None) -> Response:
        if registro.limpia_tareas():
            return JSONResponse({"disponible": False})
        datos = await asyncio.to_thread(limpieza.resumen, nucleo, ahora())
        return JSONResponse({**datos, **({"aviso": aviso} if aviso else {})})

    def solo_sin_otra() -> None:
        if registro.limpia_tareas():
            raise ValueError(i18n.t("En esta instalación la limpieza la hace una extensión."))

    async def pedido(request: Request) -> tuple[str, str]:
        solo_sin_otra()
        body = await leer_json(request)
        tid, huella = body.get("id"), body.get("huella", "")
        if not isinstance(tid, str) or not isinstance(huella, str):
            raise ValueError("id, huella")
        return tid, huella

    def no_vale(exc: limpieza.YaNoVale) -> Response:
        return JSONResponse({"error": str(exc)}, status_code=409)

    @protegido(False)
    async def ver(request: Request) -> Response:
        return await vista()

    @protegido(True)
    async def aceptar(request: Request) -> Response:
        tid, huella = await pedido(request)
        try:
            await limpieza.aceptar(nucleo, tid, huella, ahora())
        except limpieza.YaNoVale as exc:
            return no_vale(exc)
        return await vista()

    @protegido(True)
    async def descartar(request: Request) -> Response:
        tid, huella = await pedido(request)
        try:
            await asyncio.to_thread(limpieza.descartar, store, tid, huella, ahora())
        except limpieza.YaNoVale as exc:
            return no_vale(exc)
        return await vista()

    @protegido(True)
    async def deshacer(request: Request) -> Response:
        tid, _ = await pedido(request)
        try:
            hecho = await asyncio.to_thread(limpieza.deshacer, nucleo, tid, ahora())
        except limpieza.YaNoVale as exc:
            return no_vale(exc)
        return await vista(hecho["aviso"])

    @protegido(True)
    async def poner(request: Request) -> Response:
        solo_sin_otra()
        limpieza.elegir_frecuencia(store, (await leer_json(request)).get("frecuencia"))
        return await vista()

    @protegido(True)
    async def revisar(request: Request) -> Response:
        solo_sin_otra()
        await leer_json(request)
        limpieza.lanzar_revision(nucleo, ahora())
        return await vista()

    return [
        Route("/api/limpieza", ver),
        Route("/api/limpieza", poner, methods=["PUT"]),
        Route("/api/limpieza/aceptar", aceptar, methods=["POST"]),
        Route("/api/limpieza/descartar", descartar, methods=["POST"]),
        Route("/api/limpieza/deshacer", deshacer, methods=["POST"]),
        Route("/api/limpieza/revisar", revisar, methods=["POST"]),
    ]
