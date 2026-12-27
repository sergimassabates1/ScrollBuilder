"""Pedir la estrella de GitHub una sola vez, cuando la app ya ha servido.

- `POST /api/pedir-estrella`: la web lo llama tras cada carta contestada. Cuenta las respuestas y,
  al llegar a `TRAS_RESPUESTAS`, devuelve `{"pedir": true}` esa única vez y queda apuntado. No llama
  a GitHub ni sabe si se da la estrella: nada se da a cambio.

Se guarda en el store (no en el navegador): una sola petición aunque se use el móvil y el PC.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja.store import Store, VersionConflict

TRAS_RESPUESTAS = 5
_DOC = ("config", "pedirEstrella")

Handler = Callable[[Request], Awaitable[Response]]


def apuntar(store: Store) -> bool:
    """Apunta una respuesta. `True` solo la vez que toca pedir la estrella."""
    for _ in range(3):
        doc = store.get(*_DOC)
        datos = doc["data"] if doc else {}
        if datos.get("pedida"):
            return False
        respuestas = int(datos.get("respuestas", 0)) + 1
        pedir = respuestas >= TRAS_RESPUESTAS
        try:
            store.set(
                *_DOC,
                {"respuestas": respuestas, "pedida": pedir},
                doc["version"] if doc else None,
            )
        except VersionConflict:
            continue  # otra respuesta a la vez (otro dispositivo): se vuelve a leer
        return pedir
    return False


def rutas(
    store: Store, *, protegido: Callable[[bool], Callable[[Handler], Handler]]
) -> list[Route]:
    @protegido(True)
    async def respondida(request: Request) -> Response:
        return JSONResponse({"pedir": apuntar(store)})

    return [Route("/api/pedir-estrella", respondida, methods=["POST"])]
