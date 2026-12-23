"""Rutas para añadir proyectos desde la web, con el login y el CSRF del núcleo.

- `GET /api/proyectos/candidatos`: repos git del equipo que aún no son proyectos.
- `POST /api/proyectos` `{ruta, nombre?}`: añade la carpeta (`proyectos.py`).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import proyectos
from bandeja.config import Config

Handler = Callable[[Request], Awaitable[Response]]


def rutas(
    cfg: Config,
    config_ruta: Path | None,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
    al_anadir: Callable[[], object],
) -> list[Route]:
    @protegido(False)
    async def candidatos(request: Request) -> Response:
        lista, incompleto = await asyncio.to_thread(proyectos.candidatos, cfg, config_ruta)
        return JSONResponse({"candidatos": lista, "incompleto": incompleto})

    @protegido(True)
    async def nuevo(request: Request) -> Response:
        body = await leer_json(request)
        ruta, nombre = body.get("ruta"), body.get("nombre")
        if not isinstance(ruta, str) or not isinstance(nombre, str | None):
            raise ValueError("Escribe la ruta de la carpeta, por ejemplo ~/proyectos/mi-web.")
        sid, nombre = await asyncio.to_thread(proyectos.anadir, cfg, config_ruta, ruta, nombre)
        al_anadir()
        return JSONResponse({"id": sid, "name": nombre})

    return [
        Route("/api/proyectos/candidatos", candidatos),
        Route("/api/proyectos", nuevo, methods=["POST"]),
    ]
