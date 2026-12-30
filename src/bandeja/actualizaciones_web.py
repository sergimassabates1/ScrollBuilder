"""API de las actualizaciones: la tarjeta de la primera vez y Ajustes.

- `GET /api/actualizaciones`: si puede actualizarse sola, qué se eligió y qué pasó la última vez.
- `POST /api/actualizaciones/decidir` `{activar: bool}`: el sí o el no. Sin el sí no sale nada.
- `POST /api/actualizaciones/visto`: ya vio el aviso de la última vuelta atrás.

El canal `main` no se elige aquí: solo en el equipo, con `bandeja actualizar canal main`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import __version__, i18n
from bandeja import actualizacion as act

Handler = Callable[[Request], Awaitable[Response]]


def rutas(
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
) -> list[Route]:
    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(act.resumen, __version__))

    @protegido(True)
    async def decidir(request: Request) -> Response:
        activar = (await leer_json(request)).get("activar")
        if not isinstance(activar, bool):
            raise ValueError(i18n.t("falta `activar` (true o false)"))
        if motivo := await asyncio.to_thread(act.decidir, activar):
            raise ValueError(i18n.t(motivo))
        return JSONResponse(await asyncio.to_thread(act.resumen, __version__))

    @protegido(True)
    async def visto(request: Request) -> Response:
        def _marcar() -> None:
            if ultimo := act.leer_estado().get("ultimo"):
                act.guardar_estado(ultimo={**ultimo, "visto": True})

        await asyncio.to_thread(_marcar)
        return Response(status_code=204)

    return [
        Route("/api/actualizaciones", ver),
        Route("/api/actualizaciones/decidir", decidir, methods=["POST"]),
        Route("/api/actualizaciones/visto", visto, methods=["POST"]),
    ]
