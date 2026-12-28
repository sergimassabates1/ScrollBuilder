"""Rutas de Ajustes: «Solo la carpeta del proyecto». La vista es `web/ajustes-carpeta.js`.

- `GET /api/solo-carpeta`: `{activo}`.
- `PUT /api/solo-carpeta`: `{activo}`; devuelve lo mismo que el GET.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n, solo_carpeta
from bandeja.config import Config

Handler = Callable[[Request], Awaitable[Response]]


def rutas(
    cfg: Config,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
) -> list[Route]:
    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse({"activo": solo_carpeta.activo(cfg)})

    @protegido(True)
    async def poner(request: Request) -> Response:
        nuevo = (await leer_json(request)).get("activo")
        if not isinstance(nuevo, bool):
            raise ValueError(i18n.t("falta activo"))
        solo_carpeta.poner(cfg, nuevo)
        return JSONResponse({"activo": solo_carpeta.activo(cfg)})

    return [
        Route("/api/solo-carpeta", ver),
        Route("/api/solo-carpeta", poner, methods=["PUT"]),
    ]
