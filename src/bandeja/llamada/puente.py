"""El puente entre el navegador y una nube de voz que no admite conexión desde él (Qwen,
OpenRouter): el navegador habla el formato de Gemini Live y un `Traductor` lo pasa al de la nube."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Callable, Mapping
from typing import Any, Protocol

TIMEOUT_CONEXION_S = 15
VIGILA_S = 0.5  # cada cuánto se mira, aunque nadie hable, que el sí sigue ahí
# Cierre del WebSocket del navegador cuando la persona retira su sí o borra la clave.
CIERRE_RETIRADO = 4403
MOTIVO_RETIRADO = "consentimiento retirado"


class _Retirado(Exception):
    """Ya no hay permiso para mandar nada a la nube."""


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
    vigente: Callable[[], bool] | None = None,
) -> None:
    """Pasa mensajes entre el WebSocket del navegador (Starlette) y la nube hasta que uno cierre.

    `listo_sin_aviso_s`: si la nube no confirma el `session.update` ni lo rechaza en ese tiempo, se
    da la llamada por lista (hay traductores de terceros que no mandan `session.updated`).

    `vigente`: ¿sigue habiendo sí y clave? Se mira antes de cada envío a la nube y cada `VIGILA_S`;
    en cuanto es falso no sale nada más y la llamada se cierra (`CIERRE_RETIRADO`). Si no se puede
    saber (lanza), cuenta como falso."""

    def permitido() -> bool:
        if vigente is None:
            return True
        try:
            return vigente()
        except Exception:  # sin poder saberlo, no se envía
            return False

    async def retirar() -> None:
        with contextlib.suppress(Exception):  # ya estaba cerrado
            await navegador.close(code=CIERRE_RETIRADO, reason=MOTIVO_RETIRADO)

    try:
        async with remoto_cm as remoto:

            async def enviar(ev: Mapping[str, Any]) -> None:
                if not permitido():
                    raise _Retirado
                await remoto.send(json.dumps(ev))

            await enviar(inicial)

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
                        await enviar(ev)

            async def hacia_navegador() -> None:
                async for crudo in remoto:
                    try:
                        ev = json.loads(crudo)
                    except ValueError:
                        continue
                    a_nube, a_navegador = t.de_nube(ev)
                    for e in a_nube:
                        await enviar(e)
                    for m in a_navegador:
                        await navegador.send_text(json.dumps(m))

            async def sin_aviso(espera: float) -> None:
                await asyncio.sleep(espera)
                if not t.listo:
                    t.listo = True
                    await navegador.send_text(json.dumps({"setupComplete": {}}))

            async def vigilar() -> None:
                while permitido():
                    await asyncio.sleep(VIGILA_S)
                raise _Retirado

            tareas = [
                asyncio.ensure_future(hacia_nube()),
                asyncio.ensure_future(hacia_navegador()),
                asyncio.ensure_future(vigilar()),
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
            fallos = [e for h in hecho if (e := h.exception()) is not None]
            # Se avisa al navegador antes de esperar a que la nube cierre.
            if not permitido() or any(isinstance(e, _Retirado) for e in fallos):
                await retirar()
                return
            if fallos:
                raise fallos[0]
    except _Retirado:  # retirado mientras se abría la conexión
        await retirar()
        return
    except Exception as exc:  # red, clave rechazada, error de la nube…
        motivo = str(exc).replace(clave, "…")[:120] or exc.__class__.__name__
        with contextlib.suppress(Exception):  # ya estaba cerrado
            await navegador.close(code=1011, reason=motivo)
        return
    with contextlib.suppress(Exception):
        await navegador.close(code=1000)
