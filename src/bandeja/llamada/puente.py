"""El puente entre el navegador y una nube de voz que no admite conexión desde él (Qwen,
OpenRouter): el navegador habla el formato de Gemini Live y un `Traductor` lo pasa al de la nube."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Mapping
from typing import Any, Protocol

TIMEOUT_CONEXION_S = 15


class Traductor(Protocol):
    """Los dos lados de una conexión, sin red. `listo`: la nube ya aceptó el `session.update` y el
    navegador puede mandar audio."""

    listo: bool

    def a_nube(self, m: Any) -> list[dict[str, Any]]:
        """Un mensaje del navegador → eventos para la nube."""
        ...

    def de_nube(self, ev: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Un evento de la nube → `(para la nube, para el navegador)`. Si la llamada no puede
        seguir, lanza."""
        ...


def abrir(url: str, cabeceras: Mapping[str, str]) -> Any:
    """La conexión real con la nube (en los tests se sustituye por una falsa)."""
    import websockets

    return websockets.connect(
        url,
        additional_headers=dict(cabeceras),
        open_timeout=TIMEOUT_CONEXION_S,
        max_size=8 * 1024 * 1024,
    )


async def tender(
    navegador: Any,
    remoto_cm: Any,
    inicial: Mapping[str, Any],
    t: Traductor,
    *,
    clave: str,
    sesion_max_s: float,
    listo_sin_aviso_s: float | None = None,
) -> None:
    """Pasa mensajes entre el WebSocket del navegador (Starlette) y la nube hasta que uno cierre.

    `listo_sin_aviso_s`: si la nube no confirma el `session.update` ni lo rechaza en ese tiempo, se
    da la llamada por lista (hay traductores de terceros que no mandan `session.updated`)."""
    try:
        async with remoto_cm as remoto:
            await remoto.send(json.dumps(inicial))

            async def hacia_nube() -> None:
                while True:
                    mensaje = await navegador.receive()
                    if mensaje.get("type") == "websocket.disconnect":
                        return
                    crudo = mensaje.get("text")
                    if crudo is None and mensaje.get("bytes"):
                        crudo = mensaje["bytes"].decode("utf-8", "replace")
                    try:
                        m = json.loads(crudo or "")
                    except ValueError:
                        continue
                    if not t.listo:
                        # Hasta que la nube acepte el setup no se manda audio (Qwen lo exige).
                        continue
                    for ev in t.a_nube(m):
                        await remoto.send(json.dumps(ev))

            async def hacia_navegador() -> None:
                async for crudo in remoto:
                    try:
                        ev = json.loads(crudo)
                    except ValueError:
                        continue
                    a_nube, a_navegador = t.de_nube(ev)
                    for e in a_nube:
                        await remoto.send(json.dumps(e))
                    for m in a_navegador:
                        await navegador.send_text(json.dumps(m))

            async def sin_aviso(espera: float) -> None:
                await asyncio.sleep(espera)
                if not t.listo:
                    t.listo = True
                    await navegador.send_text(json.dumps({"setupComplete": {}}))

            tareas = [
                asyncio.ensure_future(hacia_nube()),
                asyncio.ensure_future(hacia_navegador()),
            ]
            aviso = (
                asyncio.ensure_future(sin_aviso(listo_sin_aviso_s))
                if listo_sin_aviso_s is not None
                else None
            )
            hecho, pendientes = await asyncio.wait(
                tareas, timeout=sesion_max_s, return_when=asyncio.FIRST_COMPLETED
            )
            for p in (*pendientes, *([aviso] if aviso else [])):
                p.cancel()
            for h in hecho:
                exc = h.exception()
                if exc is not None:
                    raise exc
    except Exception as exc:  # red, clave rechazada, error de la nube…
        motivo = str(exc).replace(clave, "…")[:120] or exc.__class__.__name__
        with contextlib.suppress(Exception):  # ya estaba cerrado
            await navegador.close(code=1011, reason=motivo)
        return
    with contextlib.suppress(Exception):
        await navegador.close(code=1000)
