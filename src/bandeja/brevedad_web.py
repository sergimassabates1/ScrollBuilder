"""Rutas de Ajustes: «Respuestas más cortas». La vista es `web/ajustes-brevedad.js`.

- `GET /api/brevedad`: los modos con nombre y ayuda, el vigente, el de serie y la versión.
- `PUT /api/brevedad`: `{if_version, modo}`; devuelve lo mismo que el GET.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import brevedad, i18n
from bandeja.store import Store

Handler = Callable[[Request], Awaitable[Response]]


def vista(store: Store) -> dict[str, Any]:
    return {
        "modos": [
            {"id": m, **{k: i18n.t(v) for k, v in d.items()}} for m, d in brevedad.MODOS.items()
        ],
        **brevedad.leer(store),
    }


def rutas(
    store: Store,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
    version: Callable[[dict[str, Any]], int],
) -> list[Route]:
    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(vista(store))

    @protegido(True)
    async def poner(request: Request) -> Response:
        body = await leer_json(request)
        nuevo = body.get("modo")
        if not isinstance(nuevo, str):
            raise ValueError(i18n.t("falta modo"))
        brevedad.guardar(store, nuevo, if_version=version(body), by=brevedad.QUIEN)
        return JSONResponse(vista(store))

    return [
        Route("/api/brevedad", ver),
        Route("/api/brevedad", poner, methods=["PUT"]),
    ]
