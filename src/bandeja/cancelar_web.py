"""Rutas de cancelar una tarea (`bandeja.cancelar`). La web es `web/cancelar.js`.

- `POST /api/tareas/{id}/cancelar` `{if_version, motivo?, dependientes: mantener|quitar|cancelar}`.
- `POST /api/tareas/{id}/descancelar`: deshace la cancelación (el «Deshacer» del aviso y «Reabrir»
  de la ficha de una cancelada).
- `GET /api/tareas/{id}/dependientes`: las tareas abiertas que la esperan.

Las tres piden la sesión de la web (y el CSRF para escribir): una conversación de Claude no la
tiene, así que no cancela por aquí.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import cancelar, pausas
from bandeja.extensiones import Nucleo

Handler = Callable[[Request], Awaitable[Response]]


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.leer_json and nucleo.version and nucleo.ahora
    assert nucleo.registro is not None
    store, runner, registro = nucleo.store, nucleo.runner, nucleo.registro
    protegido, leer_json, ahora = nucleo.protegido, nucleo.leer_json, nucleo.ahora
    version = nucleo.version

    @protegido(True)
    async def cancelar_tarea(request: Request) -> Response:
        body = await leer_json(request)
        out = await cancelar.cancelar(
            store,
            runner,
            request.path_params["id"],
            ahora(),
            if_version=version(body),
            motivo=body.get("motivo"),
            dependientes=str(body.get("dependientes") or "mantener"),
            parar_scope=pausas.parar_scope_systemd if getattr(runner, "systemd", False) else None,
            nombre=registro.directo().yo,
            reglas=registro.al_cancelar(),
        )
        return JSONResponse(out)

    @protegido(True)
    async def descancelar(request: Request) -> Response:
        tid = request.path_params["id"]
        nombre = registro.directo().yo
        return JSONResponse(cancelar.reabrir(store, tid, ahora(), nombre=nombre))

    @protegido(False)
    async def dependientes(request: Request) -> Response:
        tid = request.path_params["id"]
        if store.get("tasks", tid) is None:
            raise KeyError(tid)
        return JSONResponse({"ids": cancelar.dependientes_directas(store, tid)})

    return [
        Route("/api/tareas/{id}/cancelar", cancelar_tarea, methods=["POST"]),
        Route("/api/tareas/{id}/descancelar", descancelar, methods=["POST"]),
        Route("/api/tareas/{id}/dependientes", dependientes),
    ]
