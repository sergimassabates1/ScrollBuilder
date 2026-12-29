"""La extensión «Publicar»: lo que la persona aprueba se publica con un toque, sin permisos sueltos.

- `GET  /api/publicar/{id}`: receta, lo que saldría y versiones.
- `PUT  /api/publicar/{id}/receta`: la receta (también `publicar_web` desde una conversación).
- `PUT  /api/publicar/{id}/clave` `{clave}`: la del destino; vacía, desconecta.
- `POST /api/publicar/{id}/aprobar` `{firma}` y `/retirar`.
- `POST /api/publicar/{id}/publicar` y `/volver`.

Aún **sin pantalla**: no viene activada. Se carga con
`extensiones = ["bandeja.publicar_ext:extension"]`."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import i18n, publicar, publicar_mcp
from bandeja.extensiones import ErrorHttp, Extension, Nucleo

if TYPE_CHECKING:
    from bandeja.config import Config


def rutas(n: Nucleo) -> Sequence[BaseRoute]:
    assert n.protegido and n.leer_json, i18n.t("Nucleo sin ayudas de rutas")
    protegido, leer = n.protegido, n.leer_json
    p = publicar.Publicaciones(n.store, n.cfg)

    async def _hacer(fn: Callable[..., Any], *args: Any) -> Any:
        try:
            return await asyncio.to_thread(fn, *args)
        except publicar.ErrorPublicar as exc:
            raise ErrorHttp(409, {"error": exc.codigo, "detalle": str(exc)}) from exc

    def _ruta(accion: str, fn: Callable[[str, dict[str, Any]], Any], metodo: str) -> Route:
        @protegido(True)
        async def entrada(request: Request) -> Response:
            cuerpo = await leer(request) if await request.body() else {}
            return JSONResponse(await _hacer(fn, request.path_params["id"], cuerpo))

        return Route(f"/api/publicar/{{id}}/{accion}", entrada, methods=[metodo])

    def _clave(pid: str, cuerpo: dict[str, Any]) -> dict[str, Any]:
        p.poner_clave(pid, cuerpo.get("clave"))
        return p.estado(pid)

    @protegido(False)
    async def ver(request: Request) -> Response:
        pid = request.path_params["id"]
        return JSONResponse(await _hacer(p.estado, pid))

    return [
        Route("/api/publicar/{id}", ver),
        _ruta("receta", p.preparar, "PUT"),
        _ruta("clave", _clave, "PUT"),
        _ruta("aprobar", lambda i, c: p.aprobar(i, str(c.get("firma") or "")), "POST"),
        _ruta("retirar", lambda i, _c: p.retirar(i), "POST"),
        _ruta("publicar", lambda i, _c: p.publicar(i), "POST"),
        _ruta("volver", lambda i, _c: p.volver(i), "POST"),
    ]


def extension(cfg: Config) -> Extension:
    return Extension(
        nombre="publicar",
        rutas=rutas,
        herramientas_mcp=("bandeja.publicar_mcp:HERRAMIENTAS",),
        permisos_allow=[publicar_mcp.NOMBRE_COMPLETO],
        # Lo aprobado: ninguna sesión lo lee ni escribe con el tablero.
        privadas=(publicar.COLECCION,),
    )
