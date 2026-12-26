"""Rutas y trabajo de las oportunidades (`bandeja.oportunidades`). La web es
`mazo_web/oportunidades-carta.js` (la carta del Feed y la sección de Ajustes).

- `GET  /api/oportunidades`: `oportunidades.resumen`; con las piezas de otra extensión, solo
  `{disponible: false}` (su exploración es la suya).
- `PUT  /api/oportunidades` `{frecuencia?, modelo?, proyectos?}` y `POST .../buscar` (ahora).
- `POST .../responder` `{id, respuesta: probar|no}` y `POST .../deshacer` `{id}`.

Todas piden la sesión de la web (y el CSRF para escribir): una conversación de Claude no la tiene.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import datetime
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import i18n, oportunidades, piezas
from bandeja.config import Config
from bandeja.extensiones import ErrorHttp, Extension, Nucleo, Trabajo
from bandeja.store import Store

log = logging.getLogger(__name__)

CLAVE = "oportunidades"  # la de `/api/bandeja`
CADA_MINUTOS = 15


def rutas(n: Nucleo) -> list[BaseRoute]:
    assert n.protegido and n.leer_json and n.ahora
    protegido, leer_json, ahora = n.protegido, n.leer_json, n.ahora
    activa = piezas.propias(n.cfg)

    async def vista() -> Response:
        if not activa:
            return JSONResponse({"disponible": False})
        return JSONResponse(await asyncio.to_thread(oportunidades.resumen, n, ahora()))

    def disponible() -> None:
        if not activa:
            raise ErrorHttp(404, {"error": "no disponible"})

    def no_vale(exc: oportunidades.YaNoVale) -> Response:
        return JSONResponse({"error": str(exc)}, status_code=409)

    @protegido(False)
    async def ver(_request: Request) -> Response:
        return await vista()

    @protegido(True)
    async def configurar(request: Request) -> Response:
        disponible()
        oportunidades.elegir(n.store, n.cfg, await leer_json(request))
        return await vista()

    @protegido(True)
    async def buscar(request: Request) -> Response:
        disponible()
        await leer_json(request)
        scopes = oportunidades.elegidos(n.store, n.cfg)
        if not scopes:
            return JSONResponse({"error": i18n.t("Elige algún proyecto.")}, status_code=409)
        motivos = [oportunidades.freno(n.store, s, ahora(), a_mano=True) for s in scopes]
        if all(motivos):
            texto = (
                i18n.t("Con todo en pausa no se busca.")
                if motivos[0] in ("pausa", "pausa_proyecto")
                else i18n.t("Estás en el límite de la semana: ahora no se busca.")
            )
            return JSONResponse({"error": texto}, status_code=409)
        oportunidades.lanzar(n, ahora(), a_mano=True)
        return await vista()

    @protegido(True)
    async def responder(request: Request) -> Response:
        disponible()
        body = await leer_json(request)
        try:
            oportunidades.responder(n, str(body.get("id")), str(body.get("respuesta")), ahora())
        except oportunidades.YaNoVale as exc:
            return no_vale(exc)
        return await vista()

    @protegido(True)
    async def deshacer(request: Request) -> Response:
        disponible()
        body = await leer_json(request)
        try:
            oportunidades.deshacer(n, str(body.get("id")))
        except oportunidades.YaNoVale as exc:
            return no_vale(exc)
        return await vista()

    return [
        Route("/api/oportunidades", ver),
        Route("/api/oportunidades", configurar, methods=["PUT"]),
        Route("/api/oportunidades/buscar", buscar, methods=["POST"]),
        Route("/api/oportunidades/responder", responder, methods=["POST"]),
        Route("/api/oportunidades/deshacer", deshacer, methods=["POST"]),
    ]


def enganchar(fabrica: Any) -> Any:
    """Suma las cartas y la ronda programada a la extensión que da `fabrica` (el Mazo)."""

    def con(cfg: Config) -> Extension:
        e: Extension = fabrica(cfg)
        previos = e.bandeja

        def items(store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
            antes = previos(store, scope, ahora) if previos else {}
            try:
                cartas = oportunidades.tarjetas(store, cfg, scope, ahora)
            except Exception:  # sin estas cartas, el Feed sigue
                log.exception("oportunidades: no se pudieron montar las cartas")
                cartas = []
            return {**antes, CLAVE: cartas}

        trabajo = Trabajo(CLAVE, oportunidades.programada, cada_minutos=CADA_MINUTOS)
        return replace(e, bandeja=items, trabajos=[*e.trabajos, trabajo])

    return con
