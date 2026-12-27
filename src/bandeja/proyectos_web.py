"""Rutas para añadir proyectos desde la web, con el login y el CSRF del núcleo.

- `GET /api/proyectos/candidatos`: repos git del equipo que aún no son proyectos.
- `POST /api/proyectos` `{ruta, nombre?}`: añade la carpeta (`proyectos.py`).
- `POST /api/proyectos/plugins`: sin proyectos, añade la carpeta de los plugins propios; `{id}`
  (null si ya hay otros).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n, proyectos
from bandeja.config import Config
from bandeja.extensiones import ErrorHttp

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
            raise ValueError(
                i18n.t("Escribe la ruta de la carpeta, por ejemplo ~/proyectos/mi-web.")
            )
        try:
            sid, nombre = await asyncio.to_thread(proyectos.anadir, cfg, config_ruta, ruta, nombre)
        except proyectos.YaAnadida as e:
            cuerpo = {"error": "inválido", "detalle": str(e), "scope": e.scope}
            raise ErrorHttp(400, cuerpo) from None
        al_anadir()
        return JSONResponse({"id": sid, "name": nombre})

    @protegido(True)
    async def plugins(request: Request) -> Response:
        sid = await asyncio.to_thread(proyectos.anadir_plugins, cfg, config_ruta)
        if sid:
            al_anadir()
        return JSONResponse({"id": sid})

    return [
        Route("/api/proyectos/plugins", plugins, methods=["POST"]),
        Route("/api/proyectos/candidatos", candidatos),
        Route("/api/proyectos", nuevo, methods=["POST"]),
    ]
