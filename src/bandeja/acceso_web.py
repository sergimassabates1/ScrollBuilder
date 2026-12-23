"""Rutas de Ajustes → Acceso. La vista es `web/ajustes-acceso.js`.

- `GET /api/acceso`: el modo, lo que hay instalado, el host y los 4 últimos caracteres del token
  (nunca el token) y el resultado de la última comprobación.
- `POST /api/acceso`: `{modo: "local" | "tailscale" | "cloudflare" | "temporal", host?, token?}`.
  «cloudflare» va en dos pasos: con `token` (o el comando entero de Cloudflare) arranca el túnel;
  con `host`, pone su dirección y la comprueba (si van los dos, hace los dos). Devuelve el estado;
  la comprobación sigue en segundo plano (`comprobacion.estado == "comprobando"`) y la web sondea
  el GET.
- `POST /api/acceso/token`: `{token}` rota el token del túnel y lo reinicia con él.
- `POST /api/acceso/comprobar`: repite la comprobación.
- `POST /api/acceso/cancelar`: deshace lo que está a medias y deja el acceso que había antes.

Todas piden login y las que escriben, CSRF, como el resto de la API: desde fuera se entra siempre
con usuario y contraseña.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n
from bandeja.acceso import Acceso, ErrorAcceso
from bandeja.extensiones import ErrorHttp

Handler = Callable[[Request], Awaitable[Response]]


async def _hacer(fn: Callable[..., dict[str, Any]], *args: Any) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(fn, *args)
    except ErrorAcceso as exc:
        raise ErrorHttp(
            400,
            {
                "error": "inválido",
                "codigo": exc.codigo,
                "detalle": exc.detalle,
                **({"enlace": exc.enlace} if exc.enlace else {}),
            },
        ) from exc


def rutas(
    acceso: Acceso,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
) -> list[Route]:
    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(acceso.estado))

    @protegido(True)
    async def cambiar(request: Request) -> Response:
        body = await leer_json(request)
        modo = body.get("modo")
        if modo == "local":
            return JSONResponse(await _hacer(acceso.local))
        if modo == "tailscale":
            return JSONResponse(await _hacer(acceso.tailscale))
        if modo == "temporal":
            return JSONResponse(await _hacer(acceso.temporal))
        if modo == "cloudflare":
            token, host = body.get("token"), body.get("host")
            if not isinstance(token, str | None) or not isinstance(host, str | None):
                raise ValueError(i18n.t("token o host inválido"))
            if token and token.strip():
                estado = await _hacer(acceso.cloudflare_tunel, token)
                if not host:
                    return JSONResponse(estado)
            if not host:
                raise ValueError(i18n.t("falta el token o la dirección"))
            return JSONResponse(await _hacer(acceso.cloudflare_direccion, host))
        raise ValueError("modo desconocido")

    @protegido(True)
    async def rotar(request: Request) -> Response:
        body = await leer_json(request)
        return JSONResponse(await _hacer(acceso.rotar_token, str(body.get("token") or "")))

    @protegido(True)
    async def comprobar(request: Request) -> Response:
        return JSONResponse(await _hacer(acceso.comprobar))

    @protegido(True)
    async def cancelar(request: Request) -> Response:
        body = await leer_json(request)
        return JSONResponse(await _hacer(acceso.cancelar, body.get("direccion") is True))

    return [
        Route("/api/acceso", ver),
        Route("/api/acceso", cambiar, methods=["POST"]),
        Route("/api/acceso/token", rotar, methods=["POST"]),
        Route("/api/acceso/comprobar", comprobar, methods=["POST"]),
        Route("/api/acceso/cancelar", cancelar, methods=["POST"]),
    ]
