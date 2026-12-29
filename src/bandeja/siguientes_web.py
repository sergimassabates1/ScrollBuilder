"""Rutas y trabajo de los siguientes objetivos (`bandeja.siguientes`). La web es
`mazo_web/siguientes-carta.js` (la carta del Feed y su interruptor de Ajustes).

- `GET  /api/siguientes`: `{disponible, activo}`; `PUT` `{activo}` lo enciende o lo apaga.
- `POST /api/siguientes/responder` `{id, opcion?, texto?}` (sin ninguno, «Ahora no») y
  `POST /api/siguientes/deshacer` `{id}`.

Todas piden la sesión de la web: una conversación de Claude no puede elegir por la persona.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import piezas, siguientes
from bandeja.config import Config
from bandeja.extensiones import ErrorHttp, Extension, Nucleo, Trabajo
from bandeja.store import Store

log = logging.getLogger(__name__)

CLAVE = "siguientes"  # la de `/api/bandeja`
CADA_MINUTOS = 30


def rutas(n: Nucleo) -> list[BaseRoute]:
    assert n.protegido and n.leer_json and n.ahora
    protegido, leer_json, ahora = n.protegido, n.leer_json, n.ahora
    activa = piezas.propias(n.cfg)

    def vista() -> Response:
        return JSONResponse({"disponible": activa, "activo": activa and siguientes.activo(n.store)})

    def disponible() -> None:
        if not activa:
            raise ErrorHttp(404, {"error": "no disponible"})

    @protegido(False)
    async def ver(_request: Request) -> Response:
        return vista()

    @protegido(True)
    async def configurar(request: Request) -> Response:
        disponible()
        siguientes.elegir(n.store, await leer_json(request))
        return vista()

    @protegido(True)
    async def responder(request: Request) -> Response:
        disponible()
        body = await leer_json(request)
        try:
            siguientes.responder(
                n,
                str(body.get("id")),
                opcion=body.get("opcion"),
                texto=body.get("texto"),
                ahora=ahora(),
            )
        except siguientes.YaNoVale as exc:
            return JSONResponse({"error": str(exc)}, status_code=409)
        return vista()

    @protegido(True)
    async def deshacer(request: Request) -> Response:
        disponible()
        body = await leer_json(request)
        try:
            siguientes.deshacer(n, str(body.get("id")))
        except siguientes.YaNoVale as exc:
            return JSONResponse({"error": str(exc)}, status_code=409)
        return vista()

    return [
        Route("/api/siguientes", ver),
        Route("/api/siguientes", configurar, methods=["PUT"]),
        Route("/api/siguientes/responder", responder, methods=["POST"]),
        Route("/api/siguientes/deshacer", deshacer, methods=["POST"]),
    ]


def enganchar(fabrica: Any) -> Any:
    """Suma la carta y la mirada programada a la extensión que da `fabrica` (el Mazo)."""

    def con(cfg: Config) -> Extension:
        e: Extension = fabrica(cfg)
        previos = e.bandeja

        def items(store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
            antes = previos(store, scope, ahora) if previos else {}
            try:
                cartas = siguientes.tarjetas(store, cfg, scope, ahora)
            except Exception:  # sin estas cartas, el Feed sigue
                log.exception("siguientes: no se pudieron montar las cartas")
                cartas = []
            return {**antes, CLAVE: cartas}

        trabajo = Trabajo(CLAVE, siguientes.programada, cada_minutos=CADA_MINUTOS)
        return replace(e, bandeja=items, trabajos=[*e.trabajos, trabajo])

    return con
