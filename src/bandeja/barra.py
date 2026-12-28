"""Qué barra de navegación tiene esta instalación: la sencilla o la de siempre.

Se guarda en `config/barra` (`{"simple": bool, "ofrecer": bool}`), en la instalación: igual en el
móvil y en el ordenador. Una instalación nueva la trae sencilla. Una que ya se usaba no cambia sin
un sí: se queda como estaba y el Feed ofrece una vez «Probar» o «Seguir como ahora».

- `POST /api/barra` `{"simple": bool}`: la elección de la persona (el post o el interruptor de «Más»).
  Cualquiera de las dos cierra la oferta.
- `GET /api/barra` `{"reunionesQuitada": bool}`: la persona apagó el plugin de Reuniones (su sitio
  en la barra lo ocupa Demos). Sin el plugin en la config, la entrada se queda.

La web lo lee del tablero (`/api/datos`, colección `config`).
"""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import i18n
from bandeja.extensiones import Registro
from bandeja.store import Store, VersionConflict

_DOC = ("config", "barra")
# Lo que solo tiene quien ya ha usado esta instalación.
_USADA = ("sessions", "tasks", "scopes", "config")

Handler = Callable[[Request], Awaitable[Response]]


def sembrar(store: Store) -> None:
    """Al arrancar, antes de que nada escriba: apunta la barra que toca, una sola vez."""
    if store.get(*_DOC):
        return
    usada = any(store.list(coll) for coll in _USADA)
    with contextlib.suppress(VersionConflict):  # otro proceso la apuntó a la vez
        store.set(*_DOC, {"simple": not usada, "ofrecer": usada}, None)


def elegir(store: Store, simple: bool) -> dict[str, Any]:
    datos = {"simple": simple, "ofrecer": False}
    for _ in range(3):
        doc = store.get(*_DOC)
        try:
            store.set(*_DOC, datos, doc["version"] if doc else None)
            break
        except VersionConflict:
            continue  # otro dispositivo a la vez: se vuelve a leer
    return datos


def rutas(
    store: Store,
    registro: Registro,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
) -> list[Route]:
    @protegido(False)
    async def estado(request: Request) -> Response:
        quitada = any(
            p["id"] == "reunion" and not p["activo"] and not p["privado"]
            for p in registro.plugins_de_serie()
        )
        return JSONResponse({"reunionesQuitada": quitada})

    @protegido(True)
    async def cambiar(request: Request) -> Response:
        simple = (await leer_json(request)).get("simple")
        if not isinstance(simple, bool):
            raise ValueError(i18n.t("`simple` es true o false"))
        return JSONResponse(elegir(store, simple))

    return [Route("/api/barra", estado), Route("/api/barra", cambiar, methods=["POST"])]
