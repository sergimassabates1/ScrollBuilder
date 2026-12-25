"""Los mandos de «En directo»: parar y seguir las tareas automáticas y ver las pausadas.

- `GET /api/directo/mandos`: `{apagado, bloqueos: {scopes, proyectos}, pausadas, ficha, crea}`.
- `POST /api/directo/apagado` `{modo}` (`encendido`, `suave` o `total`), `PUT /api/directo/bloqueos`
  `{scopes}` y `POST /api/directo/tareas/{id}/pausar|reanudar`. Devuelven lo mismo que el GET y lo
  que ha pasado.

Una instalación con su propio lanzador los da en `Directo(mandos=...)`; si lanza las tareas y no los
da, la vista no ofrece ninguno.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import apagado, automaticas, bloqueos, i18n, pausas
from bandeja.extensiones import ErrorHttp, Mandos, Nucleo
from bandeja.store import Store


def pausadas(store: Store) -> list[dict[str, Any]]:
    """Las tareas paradas a medias, la que más lleva primero."""
    out = []
    for d in store.list(pausas.COLECCION):
        tarea = store.get("tasks", d["id"])
        out.append(
            {
                "task": d["id"],
                "title": (tarea["data"].get("title") if tarea else None) or d["id"],
                "scope": d["data"].get("scope") or (tarea["data"].get("scope") if tarea else None),
                "at": d["data"].get("at"),
                "motivo": i18n.t(str(d["data"].get("motivo") or "")),
                "sessions": list(d["data"].get("sessions") or []),
            }
        )
    return sorted(out, key=lambda p: str(p["at"] or ""))


def _proyectos(nucleo: Nucleo) -> list[dict[str, str]]:
    """Los proyectos con las tareas automáticas encendidas o parados. Con todas apagadas no hay nada
    que apagar y el mando no sale, salvo con todo en pausa: desde él se quita."""
    bloqueado = bloqueos.leer(nucleo.store)
    encendidos = set(automaticas.leer(nucleo.store).proyectos) & set(nucleo.cfg.scopes)
    if not encendidos and not bloqueado.todo:
        return []
    vistos = encendidos | bloqueado.scopes
    return [
        {"id": sid, "nombre": s.name}
        for sid, s in nucleo.cfg.scopes.items()
        if bloqueado.todo or sid in vistos
    ]


def _ver(nucleo: Nucleo) -> dict[str, Any]:
    return {
        "apagado": apagado.modo(nucleo.store),
        "bloqueos": {**bloqueos.leer(nucleo.store).to_dict(), "proyectos": _proyectos(nucleo)},
        "pausadas": pausadas(nucleo.store),
    }


def _bloquear(nucleo: Nucleo, cambios: dict[str, Any], ahora: datetime) -> None:
    conocidos = {*nucleo.cfg.scopes, *bloqueos.leer(nucleo.store).scopes}
    bloqueos.guardar(nucleo.store, cambios, ahora, "yo", conocidos)


async def _pausar(nucleo: Nucleo, tid: str, ahora: datetime) -> dict[str, Any]:
    await automaticas.pausar(nucleo, tid, ahora)
    return {}


async def _reanudar(nucleo: Nucleo, tid: str, ahora: datetime) -> dict[str, Any]:
    return {"reanudada": await automaticas.reanudar(nucleo, tid, ahora)}


# El botón «Pausar» de la ficha ya lo pone la web del paquete (`ficha` falso)
PAQUETE = Mandos(_ver, automaticas.apagar, _bloquear, _pausar, _reanudar)


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.leer_json and nucleo.ahora and nucleo.registro is not None
    protegido, leer_json = nucleo.protegido, nucleo.leer_json
    ahora, registro = nucleo.ahora, nucleo.registro

    def mandos() -> Mandos | None:
        propios = registro.directo().mandos
        return propios or (None if registro.lanza_tareas() else PAQUETE)

    def obligados() -> Mandos:
        if (m := mandos()) is None:
            raise ErrorHttp(
                403,
                {
                    "error": "no disponible",
                    "detalle": i18n.t("En esta instalación las tareas ya las lanza una extensión."),
                },
            )
        return m

    async def respuesta(m: Mandos, **mas: Any) -> Response:
        return JSONResponse({**await asyncio.to_thread(m.ver, nucleo), **mas})

    @protegido(False)
    async def ver(request: Request) -> Response:
        if (m := mandos()) is None:
            vacio: dict[str, list[str]] = {"scopes": [], "proyectos": []}
            return JSONResponse({"apagado": "encendido", "bloqueos": vacio, "pausadas": []})
        return await respuesta(m)

    @protegido(True)
    async def apagar(request: Request) -> Response:
        m = obligados()
        modo = (await leer_json(request)).get("modo")
        return await respuesta(m, hecho=await m.apagar(nucleo, modo, ahora()))

    @protegido(True)
    async def bloquear(request: Request) -> Response:
        m = obligados()
        m.bloquear(nucleo, await leer_json(request), ahora())
        return await respuesta(m)

    def de_tarea(accion: Callable[[Mandos], Callable[..., Awaitable[dict[str, Any]]]]) -> Any:
        @protegido(True)
        async def ruta(request: Request) -> Response:
            m = obligados()
            hecho = await accion(m)(nucleo, request.path_params["id"], ahora())
            return await respuesta(m, **hecho)

        return ruta

    return [
        Route("/api/directo/mandos", ver),
        Route("/api/directo/apagado", apagar, methods=["POST"]),
        Route("/api/directo/bloqueos", bloquear, methods=["PUT"]),
        Route("/api/directo/tareas/{id}/pausar", de_tarea(lambda m: m.pausar), methods=["POST"]),
        Route(
            "/api/directo/tareas/{id}/reanudar", de_tarea(lambda m: m.reanudar), methods=["POST"]
        ),
    ]
