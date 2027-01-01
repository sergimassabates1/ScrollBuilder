"""La extensión «círculo»: en «En directo», las tareas en anillos y el límite de cada proyecto.

- `GET /api/circulo`: proyectos, tareas abiertas, gasto de la semana y límites (`circulo.vista`).
- `PUT /api/circulo/limites/{id}` `{limite}`: millones de tokens a la semana; `null` lo quita.
- `GET /api/circulo/fotos` y `GET /api/circulo/fotos/{id}`: las fotos guardadas y el círculo de una.
- `GET /api/circulo/movimientos?desde=<ISO>`: terminadas y empezadas desde entonces.

Se carga con `extensiones = ["bandeja.circulo_ext:extension"]`. La lógica está en `circulo.py` y
`circulo_historia.py` (que guarda una foto cada 2 h); la web, en `circulo_web/`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from bandeja import circulo, circulo_historia, i18n
from bandeja.extensiones import Extension, Nucleo, Registro, Trabajo, Vista

if TYPE_CHECKING:
    from bandeja.config import Config
    from bandeja.store import Store

WEB = Path(__file__).resolve().parent / "circulo_web"
NOMBRE = "circulo"


def _calculo(n: Nucleo) -> circulo_historia.Calculo:
    return partial(circulo.calcular, n.cfg, registro=n.registro or Registro())


def rutas(n: Nucleo) -> Sequence[BaseRoute]:
    assert n.protegido and n.leer_json and n.ahora, i18n.t("Nucleo sin ayudas de rutas")
    protegido, leer_json, ahora = n.protegido, n.leer_json, n.ahora

    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(_vista))

    @protegido(True)
    async def limitar(request: Request) -> Response:
        cuerpo = await leer_json(request)
        if "limite" not in cuerpo:
            raise ValueError(i18n.t("falta `limite` (un número, o null para quitarlo)"))
        pid = request.path_params["id"]
        await asyncio.to_thread(circulo.fijar, n.cfg, n.store, pid, cuerpo["limite"])
        return JSONResponse(await asyncio.to_thread(_vista))

    def _vista() -> dict[str, Any]:
        return circulo.vista(n.cfg, n.store, ahora(), n.registro or Registro())

    @protegido(False)
    async def fotos(request: Request) -> Response:
        datos = await asyncio.to_thread(circulo_historia.indice, n.store)
        return JSONResponse({"fotos": datos, "cadaHoras": circulo_historia.CADA_HORAS})

    @protegido(False)
    async def una_foto(request: Request) -> Response:
        datos = await asyncio.to_thread(
            circulo_historia.vista,
            n.store,
            request.path_params["id"],
            ahora(),
            _calculo(n),
        )
        return JSONResponse(datos)

    @protegido(False)
    async def movimientos(request: Request) -> Response:
        datos = await asyncio.to_thread(
            circulo_historia.movimientos,
            n.store,
            request.query_params.get("desde"),
            ahora(),
            _calculo(n),
        )
        return JSONResponse(datos)

    return [
        Route("/api/circulo", ver),
        Route("/api/circulo/fotos", fotos),
        Route("/api/circulo/fotos/{id}", una_foto),
        Route("/api/circulo/movimientos", movimientos),
        Route("/api/circulo/limites/{id}", limitar, methods=["PUT"]),
    ]


def extension(cfg: Config) -> Extension:
    """La fábrica que carga `extensiones = ["bandeja.circulo_ext:extension"]`."""

    def frena(store: Store, sesion: Mapping[str, Any]) -> str | None:
        pid = str(sesion.get("scope") or "")
        return circulo.frena(cfg, store, pid, datetime.now(UTC)) if pid else None

    async def calentar(n: Nucleo) -> None:
        # La primera lectura del historial, fuera del bucle del servidor.
        await asyncio.to_thread(circulo.consumo, n.store, datetime.now(UTC))

    async def fotografiar(n: Nucleo, ahora: datetime) -> bool:
        return await asyncio.to_thread(circulo_historia.guardar_foto, n.store, ahora, _calculo(n))

    async def al_dia(n: Nucleo, ahora: datetime) -> bool:
        from bandeja import directo_semana  # llega hasta el lanzador, que importa las extensiones

        return await asyncio.to_thread(directo_semana.poner_al_dia, n, ahora)

    return Extension(
        nombre=NOMBRE,
        trabajos=(Trabajo("foto", fotografiar), Trabajo("limites", al_dia)),
        rutas=rutas,
        vistas=(Vista("circulo", i18n.t("Círculo y límites"), "circulo.js", css=("circulo.css",)),),
        estaticos=WEB,
        frena_run=frena,
        al_arrancar=calentar,
        # El límite lo pone la persona en la web: `bandeja tablero` no lo escribe, ni tampoco los
        # runs y las sesiones de los que sale el gasto (`cli_tablero.SOLO_LECTURA`).
        privadas=(circulo.COLECCION, circulo_historia.COLECCION),
    )
