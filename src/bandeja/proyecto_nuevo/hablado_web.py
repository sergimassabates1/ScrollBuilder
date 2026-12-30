"""Las rutas de crear un proyecto hablando (`hablado.py`), con login y CSRF.

- `GET  /api/proyecto-nuevo`: `{borrador, proyectos}`; el borrador o null.
- `POST /api/proyecto-nuevo/contar` `{texto}`: guarda lo contado y lo lee en segundo plano.
- `POST /api/proyecto-nuevo/reintentar`: vuelve a leer lo que quedó sin leer.
- `POST /api/proyecto-nuevo/cambiar` `{cambios}`: lo que la persona corrige tocando.
- `POST /api/proyecto-nuevo/descartar`: borra el borrador.
- `POST /api/proyecto-nuevo/marca` `{borrador, accion, marca?}`: «Crear logo y marca» (`crear`),
  «Otra marca» (`otra`, con el id de la que se ve), `reintentar` lo que falló o `seguir` sin ello.
- `GET  /api/proyecto-nuevo/logo`: el logo del borrador, aislado como los de la bienvenida.
- `GET  /api/proyecto-nuevo/web`: la página web del borrador, y `.../web/{id}` la guardada en la
  carpeta de un proyecto. En `sandbox` y sin nada de fuera: ni scripts, ni red, ni la app.
- `GET  /api/proyecto-nuevo/tarjeta/{id}`: `{recien}`, con lo que se enseña al empezar en un
  proyecto creado aquí (`{name, logo, web, objetivo, esperando}`), o null.
- `POST /api/proyecto-nuevo/crear` `{borrador, sinLoPendiente?}`: el proyecto, sus objetivos y sus
  colores y su página en `web/index.html`; `{id, name, creado, faltan, sinGuardar}`. Repetirlo
  devuelve el mismo proyecto.
- `POST /api/proyecto-nuevo/completar` `{borrador}`: reintenta lo que faltó.
- `POST /api/proyecto-nuevo/pendientes`: al abrir la app, retoma la marca que se quedó a deber a
  proyectos ya creados; `{sinLogo: [nombres]}` de los que se han dejado de pedir. Con
  `{reintentar: id}`, vuelve a pedir la de ese y responde cuando contesta.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from bandeja import proyectos
from bandeja.bienvenida_web import _AISLADO, _TIPOS
from bandeja.config import Config
from bandeja.extensiones import ErrorHttp
from bandeja.proyecto_nuevo import web_marca
from bandeja.proyecto_nuevo.hablado import Borrador
from bandeja.store import Store

Handler = Callable[[Request], Awaitable[Response]]
_AISLADA = {**_AISLADO, "Content-Security-Policy": f"{web_marca.CSP}; sandbox"}


def _pagina(crudo: bytes | None) -> Response:
    if crudo is None:
        return JSONResponse({"error": "no_existe"}, status_code=404)
    return Response(crudo, media_type="text/html; charset=utf-8", headers=_AISLADA)


def rutas(
    store: Store,
    cfg: Config,
    config_ruta: Path | None,
    runner: Any,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
    al_anadir: Callable[[], object],
) -> list[Route]:
    motor = Borrador(store, cfg, runner, config_ruta)

    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse({"borrador": motor.leer(), "proyectos": motor.proyectos()})

    @protegido(True)
    async def contar(request: Request) -> Response:
        return JSONResponse({"borrador": motor.contar((await leer_json(request)).get("texto"))})

    @protegido(True)
    async def reintentar(request: Request) -> Response:
        return JSONResponse({"borrador": motor.reintentar()})

    @protegido(True)
    async def cambiar(request: Request) -> Response:
        cambios = (await leer_json(request)).get("cambios")
        return JSONResponse({"borrador": motor.cambiar(cambios)})

    @protegido(True)
    async def descartar(request: Request) -> Response:
        motor.descartar()
        return JSONResponse({"borrador": None})

    @protegido(True)
    async def marca(request: Request) -> Response:
        c = await leer_json(request)
        hecho = motor.marca(c.get("borrador"), c.get("accion"), c.get("marca"))
        return JSONResponse({"borrador": hecho})

    @protegido(False)
    async def logo(request: Request) -> Response:
        ruta = motor.logo_borrador()
        if ruta is None:
            return JSONResponse({"error": "no_existe"}, status_code=404)
        return FileResponse(ruta, media_type=_TIPOS.get(ruta.suffix), headers=_AISLADO)

    @protegido(False)
    async def web(request: Request) -> Response:
        return _pagina(motor.web_borrador())

    @protegido(False)
    async def web_de(request: Request) -> Response:
        sid = request.path_params["id"]
        doc, sc = store.get("scopes", sid), cfg.scopes.get(sid)
        guardada = ((doc["data"].get("identidad") if doc else None) or {}).get("web")
        if sc is None or not isinstance(guardada, dict):
            return _pagina(None)
        return _pagina(web_marca.leer(sc.repo, guardada.get("ruta")))

    @protegido(False)
    async def tarjeta(request: Request) -> Response:
        return JSONResponse({"recien": motor.tarjeta(request.path_params["id"])})

    @protegido(True)
    async def crear(request: Request) -> Response:
        cuerpo = await leer_json(request)
        sin = cuerpo.get("sinLoPendiente") is True
        try:
            hecho = await asyncio.to_thread(motor.crear, sin, cuerpo.get("borrador"))
        except proyectos.YaAnadida as e:
            cuerpo = {"error": "inválido", "detalle": str(e), "scope": e.scope}
            raise ErrorHttp(400, cuerpo) from None
        if hecho["creado"]:
            al_anadir()
        return JSONResponse(hecho)

    @protegido(True)
    async def completar(request: Request) -> Response:
        borrador = (await leer_json(request)).get("borrador")
        return JSONResponse(await asyncio.to_thread(motor.completar, borrador))

    @protegido(True)
    async def pendientes(request: Request) -> Response:
        if sid := (await leer_json(request)).get("reintentar"):
            await motor.reintentar_pendiente(sid)
            return JSONResponse({})
        return JSONResponse({"sinLogo": motor.pendientes()})

    return [
        Route("/api/proyecto-nuevo/pendientes", pendientes, methods=["POST"]),
        Route("/api/proyecto-nuevo", ver),
        Route("/api/proyecto-nuevo/contar", contar, methods=["POST"]),
        Route("/api/proyecto-nuevo/reintentar", reintentar, methods=["POST"]),
        Route("/api/proyecto-nuevo/cambiar", cambiar, methods=["POST"]),
        Route("/api/proyecto-nuevo/descartar", descartar, methods=["POST"]),
        Route("/api/proyecto-nuevo/marca", marca, methods=["POST"]),
        Route("/api/proyecto-nuevo/logo", logo),
        Route("/api/proyecto-nuevo/web", web),
        Route("/api/proyecto-nuevo/web/{id}", web_de),
        Route("/api/proyecto-nuevo/tarjeta/{id}", tarjeta),
        Route("/api/proyecto-nuevo/crear", crear, methods=["POST"]),
        Route("/api/proyecto-nuevo/completar", completar, methods=["POST"]),
    ]
