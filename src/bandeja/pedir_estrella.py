"""Pedir la estrella de GitHub una sola vez, cuando la app ya ha servido.

- `POST /api/pedir-estrella`: la web lo llama tras cada carta contestada. Cuenta las respuestas y
  devuelve `{"toca": true}` desde la `TRAS_RESPUESTAS`, mientras no se haya enseñado.
- `GET /api/pedir-estrella`: lo mismo sin contar (la web recién abierta).
- `POST /api/pedir-estrella/mostrada`: la web lo llama antes de pintar. Apunta «pedida» de
  forma atómica y devuelve `{"pedir": true}` solo a quien la apuntó: con dos aparatos, sale en uno.

No llama a GitHub ni sabe si se da la estrella: nada se da a cambio. Se guarda en el store (no en el
navegador): una sola petición aunque se use el móvil y el PC.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja.store import Store, VersionConflict

TRAS_RESPUESTAS = 5
_DOC = ("config", "pedirEstrella")

Handler = Callable[[Request], Awaitable[Response]]


def _toca(datos: dict[str, Any]) -> bool:
    return not datos.get("pedida") and int(datos.get("respuestas", 0)) >= TRAS_RESPUESTAS


def toca(store: Store) -> bool:
    doc = store.get(*_DOC)
    return _toca(doc["data"] if doc else {})


def _cambiar(store: Store, cambio: Callable[[dict[str, Any]], dict[str, Any]]) -> dict[str, Any]:
    for _ in range(3):
        doc = store.get(*_DOC)
        datos = doc["data"] if doc else {}
        if datos.get("pedida"):
            break
        nuevo = cambio(datos)
        try:
            store.set(*_DOC, nuevo, doc["version"] if doc else None)
        except VersionConflict:
            continue  # otra respuesta a la vez (otro dispositivo): se vuelve a leer
        return nuevo
    return {"pedida": True}


def apuntar(store: Store) -> bool:
    """Apunta una respuesta. `True` si ya toca enseñar la petición."""
    return _toca(_cambiar(store, lambda d: {**d, "respuestas": int(d.get("respuestas", 0)) + 1}))


def reservar(store: Store) -> bool:
    """Apunta «pedida». `True` solo para quien lo apunta: ese es el único que la enseña."""
    for _ in range(3):
        doc = store.get(*_DOC)
        if not doc or not _toca(doc["data"]):
            return False
        try:
            store.set(*_DOC, {**doc["data"], "pedida": True}, doc["version"])
        except VersionConflict:
            continue
        return True
    return False


def rutas(
    store: Store, *, protegido: Callable[[bool], Callable[[Handler], Handler]]
) -> list[Route]:
    @protegido(False)
    async def estado(request: Request) -> Response:
        return JSONResponse({"toca": toca(store)})

    @protegido(True)
    async def respondida(request: Request) -> Response:
        return JSONResponse({"toca": apuntar(store)})

    @protegido(True)
    async def vista(request: Request) -> Response:
        return JSONResponse({"pedir": reservar(store)})

    return [
        Route("/api/pedir-estrella", estado, methods=["GET"]),
        Route("/api/pedir-estrella", respondida, methods=["POST"]),
        Route("/api/pedir-estrella/mostrada", vista, methods=["POST"]),
    ]
