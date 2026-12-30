"""Rutas para añadir proyectos desde la web, con el login y el CSRF del núcleo.

- `GET /api/proyectos/candidatos`: repos git del equipo que aún no son proyectos.
- `GET /api/proyectos/candidatos/logo?ruta=`: el logo que trae esa carpeta (404 si no trae).
- `POST /api/proyectos` `{ruta, nombre?}`: añade la carpeta (`proyectos.py`).
- `POST /api/proyectos/nuevo` `{nombre, origen, tipo, unidoA?, idea?, madre?, carpeta?}`: el
  proyecto entero, todo o nada (`proyecto_nuevo`). `origen: "cero"` crea la carpeta `nombre`
  dentro de `madre` (sin ella, la personal); `"empezado"` usa `carpeta`, que ya existe. `tipo`:
  `"empresa"` o `"personal"`. Responde `{id, name, carpeta, origen, tipo, unidoA, idea, creado}`;
  repetir la misma petición devuelve el mismo proyecto con `creado: false`. Lo que no vale es un
  400 `{error, detalle}`, con `scope` si la carpeta ya es otro proyecto.
- `POST /api/proyectos/<id>/carpeta` `{ruta?}`: se la pone a un proyecto que solo está en el
  tablero; sin `ruta`, crea una vacía con su nombre. Responde `{id, name, carpeta}`.
- `DELETE /api/proyectos/<id>`: lo quita (`proyectos_quitar.py`); 409 si está trabajando.
- `GET /api/proyectos/quitados` y `POST /api/proyectos/quitados/<id>`: los quitados y recuperar uno.
- `POST /api/proyectos/plugins`: sin proyectos, añade la carpeta de los plugins propios; `{id}`
  (null si ya hay otros).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n, proyecto_nuevo, proyectos, proyectos_quitar
from bandeja.config import Config
from bandeja.extensiones import ErrorHttp
from bandeja.store import Store


def _at() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


_TIPOS = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
}
# Un SVG de una carpeta es de quien la escribió: abierto a solas no ejecuta nada.
_AISLADO = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "private, max-age=300",
}

Handler = Callable[[Request], Awaitable[Response]]


def rutas(
    store: Store,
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

    @protegido(False)
    async def logo(request: Request) -> Response:
        try:
            hallado = await asyncio.to_thread(
                proyectos.logo_de, cfg, request.query_params.get("ruta", ""), config_ruta
            )
        except ValueError:
            hallado = None
        if hallado is None:
            return JSONResponse({"error": "no_existe"}, status_code=404)
        return Response(hallado.crudo, media_type=_TIPOS[hallado.extension], headers=_AISLADO)

    @protegido(True)
    async def nuevo(request: Request) -> Response:
        body = await leer_json(request)
        ruta, nombre = body.get("ruta"), body.get("nombre")
        if not isinstance(ruta, str) or not isinstance(nombre, str | None):
            raise ValueError(
                i18n.t("Escribe la ruta de la carpeta, por ejemplo ~/proyectos/mi-web.")
            )

        def poner() -> tuple[str, str]:
            real = proyectos.validar_ruta(cfg, ruta, config_ruta)
            previo = proyectos.quitado_en(config_ruta, real)
            if previo is None:
                return proyectos.anadir(cfg, config_ruta, ruta, nombre)
            # Se quitó antes: vuelve con sus conversaciones y sus tareas.
            sid = previo[0]
            return sid, proyectos_quitar.recuperar(store, cfg, config_ruta, sid, _at())

        try:
            sid, nombre = await asyncio.to_thread(poner)
        except proyectos.YaAnadida as e:
            cuerpo = {"error": "inválido", "detalle": str(e), "scope": e.scope}
            raise ErrorHttp(400, cuerpo) from None
        al_anadir()
        return JSONResponse({"id": sid, "name": nombre})

    @protegido(True)
    async def entero(request: Request) -> Response:
        body = await leer_json(request)
        try:
            hecho = await asyncio.to_thread(proyecto_nuevo.crear, store, cfg, config_ruta, body)
        except proyectos.YaAnadida as e:
            cuerpo = {"error": "inválido", "detalle": str(e), "scope": e.scope}
            raise ErrorHttp(400, cuerpo) from None
        if hecho["creado"]:
            al_anadir()
        return JSONResponse(hecho)

    @protegido(True)
    async def carpeta(request: Request) -> Response:
        ruta = (await leer_json(request)).get("ruta")
        if not isinstance(ruta, str | None):
            raise ValueError(i18n.t("{0}: tiene que ser un texto").format("ruta"))
        sid = request.path_params["id"]
        try:
            hecho = await asyncio.to_thread(
                proyecto_nuevo.poner_carpeta, store, cfg, config_ruta, sid, ruta
            )
        except proyectos.YaAnadida as e:
            cuerpo = {"error": "inválido", "detalle": str(e), "scope": e.scope}
            raise ErrorHttp(400, cuerpo) from None
        al_anadir()
        return JSONResponse(hecho)

    @protegido(True)
    async def plugins(request: Request) -> Response:
        sid = await asyncio.to_thread(proyectos.anadir_plugins, cfg, config_ruta)
        if sid:
            al_anadir()
        return JSONResponse({"id": sid})

    @protegido(True)
    async def quitar(request: Request) -> Response:
        sid = request.path_params["id"]
        try:
            nombre = await asyncio.to_thread(
                proyectos_quitar.quitar, store, cfg, config_ruta, sid, _at()
            )
        except proyectos_quitar.Trabajando as e:
            raise ErrorHttp(409, {"error": "trabajando", "detalle": str(e)}) from None
        al_anadir()
        return JSONResponse({"id": sid, "name": nombre})

    @protegido(False)
    async def quitados(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(proyectos_quitar.quitados, cfg, config_ruta))

    @protegido(True)
    async def recuperar(request: Request) -> Response:
        sid = request.path_params["id"]
        nombre = await asyncio.to_thread(
            proyectos_quitar.recuperar, store, cfg, config_ruta, sid, _at()
        )
        al_anadir()
        return JSONResponse({"id": sid, "name": nombre})

    return [
        Route("/api/proyectos/quitados", quitados),
        Route("/api/proyectos/quitados/{id}", recuperar, methods=["POST"]),
        Route("/api/proyectos/{id}/carpeta", carpeta, methods=["POST"]),
        Route("/api/proyectos/{id}", quitar, methods=["DELETE"]),
        Route("/api/proyectos/plugins", plugins, methods=["POST"]),
        Route("/api/proyectos/candidatos", candidatos),
        Route("/api/proyectos/candidatos/logo", logo),
        Route("/api/proyectos/nuevo", entero, methods=["POST"]),
        Route("/api/proyectos", nuevo, methods=["POST"]),
    ]
