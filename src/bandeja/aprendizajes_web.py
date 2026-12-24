"""Ajustes, bloque «Lo que he aprendido de ti» y el enganche de `aprendizajes` en una extensión.

- `GET /api/aprendizajes`: `{items: [{id, version, texto, proyecto, proyecto_nombre, estado}]}`.
- `PUT /api/aprendizajes/{id}`: `{if_version, texto?, estado?}`.
- `DELETE /api/aprendizajes/{id}`: `{if_version}`.

La vista es `mazo_web/aprendizajes.js`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import aprendizajes
from bandeja.config import Config
from bandeja.extensiones import Extension, Nucleo, Vista


def rutas(n: Nucleo) -> list[BaseRoute]:
    assert n.protegido and n.leer_json and n.version  # los pone el servidor
    leer_json, version = n.leer_json, n.version

    def vista() -> JSONResponse:
        nombres = {i: s.name for i, s in n.cfg.scopes.items()}
        items = [
            {
                "id": d["id"],
                "version": d["version"],
                "texto": d["data"].get("texto"),
                "estado": d["data"].get("estado"),
                "proyecto": (p := d["data"].get("proyecto")),
                "proyecto_nombre": nombres.get(p, p) if p else None,
            }
            for d in reversed(aprendizajes.listar(n.store))
        ]
        return JSONResponse({"items": items})

    @n.protegido(False)
    async def ver(request: Request) -> Response:
        return vista()

    @n.protegido(True)
    async def cambiar(request: Request) -> Response:
        body = await leer_json(request)
        apr = request.path_params["id"]
        if request.method == "DELETE":
            n.store.delete(aprendizajes.COLECCION, apr, version(body))
            return vista()
        cambios: dict[str, Any] = {}
        if "texto" in body:
            cambios["texto"] = aprendizajes.limpiar(body["texto"])
        if "estado" in body:
            if body["estado"] not in aprendizajes.ESTADOS:
                raise ValueError("estado desconocido")
            cambios["estado"] = body["estado"]
        if not cambios:
            raise ValueError("no hay cambios")
        if n.store.get(aprendizajes.COLECCION, apr) is None:
            raise KeyError(apr)
        n.store.update(aprendizajes.COLECCION, apr, cambios, version(body))
        return vista()

    return [
        Route("/api/aprendizajes", ver),
        Route("/api/aprendizajes/{id}", cambiar, methods=["PUT", "DELETE"]),
    ]


def con_aprendizajes(fabrica: Callable[[Config], Extension]) -> Callable[[Config], Extension]:
    """Suma a la extensión que da `fabrica` todo lo de los aprendizajes. La fábrica tiene que
    traer ya `rutas` y `estaticos`."""

    def con(cfg: Config) -> Extension:
        e = fabrica(cfg)
        suyas = e.rutas
        assert suyas
        return replace(
            e,
            rutas=lambda n: [*suyas(n), *rutas(n)],
            # Sin pestaña: el script solo registra un bloque de Ajustes y se carga al abrirlos.
            vistas=(
                *e.vistas,
                Vista(
                    "aprendizajes",
                    "Lo que he aprendido de ti",
                    "aprendizajes.js",
                    css=("aprendizajes.css",),
                    demanda="ajustes",
                ),
            ),
            # Fuera del tablero: una tarea no se escribe sus propias instrucciones.
            privadas=(*e.privadas, aprendizajes.COLECCION),
            herramientas_mcp=(*e.herramientas_mcp, "bandeja.aprendizajes:HERRAMIENTA_MCP"),
            permisos_allow=(*e.permisos_allow, aprendizajes.NOMBRE_COMPLETO),
            escucha=lambda: aprendizajes.ESCUCHA,
            regla_siempre=aprendizajes.bloque,
        )

    return con
