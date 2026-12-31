"""Lo que la persona hace con la cola desde «Ajustes, Por proyecto» (`web/cola-publicacion.js`).
Encenderla, pedir o no revisión y decir cómo se prueba solo se puede aquí, con su sesión.

- `GET  /api/cola/{id}`: ajustes y últimos cambios.
- `PUT  /api/cola/{id}` `{encendida?, revision?, avisos?, pruebas?}`.
- `POST /api/cola/{id}/reintentar`: vuelve a probar lo apartado.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import actualizacion as act
from bandeja import cola, cola_servicio, i18n
from bandeja.config import ruta_config
from bandeja.extensiones import ErrorHttp, Nucleo

PRUEBAS_MAX = 1000


def _config() -> Path:
    """La del servicio; sin él, la de este proceso."""
    elegida = act.config_del_servicio() or os.environ.get("BANDEJA_CONFIG") or ruta_config()
    return Path(elegida).expanduser().resolve()


def _poner(c: cola.Cola, pid: str, cuerpo: dict[str, Any]) -> dict[str, Any]:
    if not cuerpo or set(cuerpo) - {"encendida", "revision", "avisos", "pruebas"}:
        raise ValueError(i18n.t("faltan los cambios"))
    if len(str(cuerpo.get("pruebas") or "")) > PRUEBAS_MAX:
        raise ValueError(i18n.t("la orden de pruebas es demasiado larga"))
    encender = cuerpo.get("encendida")
    if encender is True:
        c._repo(pid)
        if motivo := cola_servicio.activar(pid, _config()):
            raise ErrorHttp(409, {"error": "cola", "detalle": motivo})
    ajustes = c.poner(pid, **cuerpo)
    if encender is False:
        cola_servicio.desactivar(pid)
    return ajustes


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.leer_json
    protegido, leer = nucleo.protegido, nucleo.leer_json

    def _cola() -> cola.Cola:
        return cola.Cola(nucleo.cfg, nucleo.store)

    async def _hacer(fn: Any, *args: Any) -> Response:
        try:
            return JSONResponse(await asyncio.to_thread(fn, *args))
        except cola.ErrorCola as exc:
            raise ErrorHttp(409, {"error": "cola", "detalle": str(exc)}) from exc

    @protegido(False)
    async def ver(request: Request) -> Response:
        return await _hacer(lambda: _cola().estado(request.path_params["id"]))

    @protegido(True)
    async def poner(request: Request) -> Response:
        pid, cuerpo = request.path_params["id"], await leer(request)

        def _fn() -> dict[str, Any]:
            c = _cola()
            _poner(c, pid, cuerpo)
            return c.estado(pid)

        return await _hacer(_fn)

    @protegido(True)
    async def reintentar(request: Request) -> Response:
        pid = request.path_params["id"]

        def _fn() -> dict[str, Any]:
            c = _cola()
            c.reintentar(pid)
            return c.estado(pid)

        return await _hacer(_fn)

    return [
        Route("/api/cola/{id}", ver),
        Route("/api/cola/{id}", poner, methods=["PUT"]),
        Route("/api/cola/{id}/reintentar", reintentar, methods=["POST"]),
    ]
