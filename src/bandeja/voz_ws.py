"""Texto en vivo por una conexión continua.

Con una petición HTTP por pasada (`/api/voz/parcial`), el navegador no pide la siguiente hasta que
le llega la anterior: el audio que se dice mientras tanto espera una ida y vuelta entera (en
producción, p50 0,7 s y p90 1,9 s por el túnel) antes de que el oído lo vea. Aquí el navegador
**empuja cada trozo de audio según sale** del micro por un WebSocket y es el núcleo quien decide
cuándo hacer la pasada: en cuanto acaba una, empieza la siguiente con todo lo que llegó entretanto,
sin esperar a nadie. El resultado vuelve por la misma conexión. La pasada es la misma
(`transcriptor.parcial`): el texto no cambia, solo cuándo se pide y cómo viaja.

Un dictado = una conexión. El audio sigue guardándose en el móvil y el HTTP sigue siendo el
respaldo: si la conexión falla, la web vuelve a subir la grabación entera por HTTP.

Protocolo:

- web → núcleo, texto `{"t":"hola","csrf","id","formato"}`: el primero, con el CSRF (así no va en la
  URL). `formato`: `webm` (trozos del MediaRecorder) o `pcm16` (PCM mono de 16 kHz, enteros de 16
  bits little-endian, que sale de un AudioWorklet en trozos de ~100 ms: sin los ~300 ms de cada
  trozo del MediaRecorder y sin decodificar).
- web → núcleo, binario: un trozo de audio, en orden.
- web → núcleo, texto `{"t":"est","desde","gen","idioma","nav"}`: lo que la web sabe (desde qué
  segundo le falta texto, su generación —sube con cada edición del usuario—, el idioma fijado y la
  métrica de la pasada anterior, como `?nav=` por HTTP).
- web → núcleo, texto `{"t":"fin"}`: parar; pasada final.
- núcleo → web `{"t":"res","parte","n","desde","gen","final","cola","pasada","r":{…}}`, con `r` como
  la respuesta de `/api/voz/parcial`.
- núcleo → web `{"t":"error","status","error"}`, y cierra.

`n`: cuántos trozos incluye la pasada (la web mide con él cuánto tardó el último en volver).
`cola`: ms desde que llegó el último trozo hasta que empezó la pasada (la espera dentro del núcleo:
la pasada anterior y el hilo del oído). `pasada`: ms de la pasada. Lo que falte hasta el total que
mide la web es la red (y la cola del propio navegador): así el log separa lo uno de lo otro.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import json
import logging
import os
import time
from collections.abc import Callable
from concurrent.futures import Executor
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState

from bandeja import i18n, voz_prioridad
from bandeja.dictado_log import dispositivo
from bandeja.voz import ID_GRABACION, MUESTREO, FueraDeOrden, Grabaciones

log = logging.getLogger("bandeja.voz_ws")

# Una conexión sin ningún mensaje en este tiempo está muerta: el MediaRecorder entrega un trozo cada
# ~0,3 s mientras se graba.
OCIOSA_S = 45.0
HOLA_S = 6.0
NAV_MAX = 64


def _hay_libreria() -> bool:
    return any(importlib.util.find_spec(m) for m in ("websockets", "wsproto"))


def disponible() -> bool:
    """¿Hay con qué servir WebSocket (uvicorn necesita `websockets` o `wsproto`)?
    `BANDEJA_DICTADO_WS=off` lo apaga (la web usa entonces HTTP, como antes)."""
    if os.environ.get("BANDEJA_DICTADO_WS", "").lower() in {"off", "0", "no"}:
        return False
    return _hay_libreria()


def origen_valido(ws: WebSocket) -> bool:
    """El `Origin` que manda el navegador es el de la propia bandeja (o no hay: un cliente sin
    navegador). Sin esto, otra web abierta en el móvil podría abrir la conexión con la cookie."""
    origen = ws.headers.get("origin")
    if not origen:
        return True
    return urlsplit(origen).netloc.lower() == ws.headers.get("host", "").lower()


class _Pcm:
    """El audio entero de un dictado en PCM de 16 kHz (float32, lo que espera el oído). Cada pasada
    solo convierte lo nuevo: con el audio entero en cada una, un dictado de media hora iría cada
    vez más lento."""

    HUECO = 5 * 60 * MUESTREO  # crece de cinco en cinco minutos

    def __init__(self) -> None:
        self._buf: Any = None
        self._n = 0
        self._suelto = b""  # el byte de una muestra cortada, para el trozo siguiente

    def sumar(self, datos: bytes, tope: int) -> Any:
        """Añade `datos` (int16 little-endian) y devuelve todo. Lo ya devuelto no cambia nunca:
        otros hilos lo siguen leyendo."""
        import numpy as np

        datos = self._suelto + datos
        if self._n * 2 + len(datos) > tope:
            raise ValueError(i18n.t("la grabación es demasiado larga"))
        pares = len(datos) // 2
        self._suelto = datos[pares * 2 :]
        fin = self._n + pares
        if self._buf is None or fin > len(self._buf):
            nuevo = np.empty(fin + self.HUECO, dtype=np.float32)
            if self._buf is not None:
                nuevo[: self._n] = self._buf[: self._n]
            self._buf = nuevo
        self._buf[self._n : fin] = np.frombuffer(datos, dtype="<i2", count=pares) / 32768.0
        self._n = fin
        return self._buf[:fin]


@dataclass
class _Estado:
    """Lo que la web dice saber, y lo que llegó y aún no se ha pasado por el oído."""

    desde: float = 0.0
    gen: int = 0
    idioma: str | None = None
    nav: str = ""
    pendiente: list[bytes] = field(default_factory=list)
    llegada: float = 0.0  # cuándo llegó el último trozo pendiente
    trozos: int = 0  # los que lleva la grabación
    pcm: _Pcm = field(default_factory=lambda: _Pcm())  # con `formato: pcm16`, el audio entero
    fin: bool = False
    cerrado: bool = False


@dataclass
class Contexto:
    """De lo que depende el servicio (lo pone `crear_app`)."""

    token_de: Callable[[Any], str | None]
    cookie_valida: Callable[[str | None], bool]
    csrf_valido: Callable[[str | None, str | None], bool]
    transcriptor: Callable[[], Any]  # bloquea (elige el proveedor): se llama en un hilo
    grabaciones: Grabaciones
    hilos: Executor
    marcar: Callable[..., None]  # _marcar_pasada de app.py
    llegada_vivo: dict[str, float]
    idiomas: Any
    tope_bytes: int


async def servir(ws: WebSocket, c: Contexto) -> None:
    token = c.token_de(ws)
    if not c.cookie_valida(token) or not origen_valido(ws):
        await ws.close(code=1008)  # antes de aceptar: el navegador lo ve como un 403
        return
    await ws.accept()
    try:
        hola = json.loads(await asyncio.wait_for(ws.receive_text(), HOLA_S))
    except (TimeoutError, ValueError, WebSocketDisconnect, RuntimeError):
        await _cerrar(ws, 4400)
        return
    id_ = str(hola.get("id") or "") if isinstance(hola, dict) else ""
    if not (isinstance(hola, dict) and hola.get("t") == "hola"):
        await _cerrar(ws, 4400)
        return
    if not c.csrf_valido(token, str(hola.get("csrf") or "")):
        await _cerrar(ws, 4403)
        return
    if not ID_GRABACION.fullmatch(id_):
        await _cerrar(ws, 4400)
        return
    transcriptor = await asyncio.to_thread(c.transcriptor)
    if transcriptor is None or not getattr(transcriptor, "en_vivo", True):
        await _enviar(ws, {"t": "error", "status": 501, "error": i18n.t("Sin texto en vivo.")})
        await _cerrar(ws, 4501)
        return

    disp = dispositivo(ws.headers.get("user-agent"))
    e = _Estado()
    es_pcm = hola.get("formato") == "pcm16"
    despertar = asyncio.Event()

    async def leer() -> None:
        try:
            while True:
                m = await asyncio.wait_for(ws.receive(), OCIOSA_S)
                if m["type"] == "websocket.disconnect":
                    return
                if (b := m.get("bytes")) is not None:
                    if b:
                        voz_prioridad.dictando()
                        e.pendiente.append(b)
                        e.llegada = time.monotonic()
                elif (t := m.get("text")) is not None:
                    _estado(e, t)
                despertar.set()
        except (TimeoutError, WebSocketDisconnect, RuntimeError):
            return
        finally:
            e.cerrado = True
            despertar.set()

    lector = asyncio.create_task(leer())
    parte = 0
    bucle = asyncio.get_running_loop()
    proxima = 0.0  # con un modelo en el procesador, las pasadas en vivo dejan hueco entre ellas
    try:
        while True:
            await despertar.wait()
            while not e.fin and not e.cerrado and (falta := proxima - time.monotonic()) > 0:
                despertar.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(despertar.wait(), falta)
            despertar.clear()
            if e.cerrado and not e.fin:
                return
            if not e.pendiente and not e.fin:
                continue
            lote, e.pendiente = e.pendiente, []
            llegada, final = e.llegada or time.monotonic(), e.fin
            e.trozos += len(lote)
            desde, gen, idioma, nav = e.desde, e.gen, e.idioma, e.nav
            e.nav = ""
            try:
                if es_pcm:
                    audio = e.pcm.sumar(b"".join(lote), c.tope_bytes)
                else:
                    audio = c.grabaciones.anadir(id_, parte, b"".join(lote), final=final)
            except FueraDeOrden:
                await _enviar(
                    ws,
                    {
                        "t": "error",
                        "status": 409,
                        "error": i18n.t("Falta un trozo de la grabación."),
                    },
                )
                return
            except ValueError:
                await _enviar(
                    ws,
                    {"t": "error", "status": 413, "error": i18n.t("El audio es demasiado largo.")},
                )
                return
            if parte == 0:
                if len(c.llegada_vivo) >= 32:
                    c.llegada_vivo.pop(next(iter(c.llegada_vivo)), None)
                c.llegada_vivo[id_] = llegada
            t_ini: list[float] = []

            def pasada(
                audio: Any = audio,
                desde: float = desde,
                idioma: str | None = idioma,
                final: bool = final,
                t_ini: list[float] = t_ini,
            ) -> dict[str, Any]:
                t_ini.append(time.monotonic())
                idioma_ok = idioma if idioma in c.idiomas else None
                anotar = getattr(transcriptor, "pasada_vista", None)
                if anotar is not None and final:
                    anotar(id_, audio, idioma_ok, True)  # la cola se transcribe a la vez
                res: dict[str, Any] = transcriptor.parcial(audio, desde, idioma_ok, final)
                if anotar is not None:
                    anotar(id_, audio, idioma_ok, final, res)
                return res

            try:
                res = await bucle.run_in_executor(c.hilos, pasada)
            except RuntimeError as exc:
                await _enviar(ws, {"t": "error", "status": 501, "error": str(exc)})
                return
            t_fin = time.monotonic()
            if cada := float(getattr(transcriptor, "cada_s", 0.0) or 0.0):
                # Como mucho la mitad del tiempo ocupado, aunque el equipo vaya lento.
                proxima = max(t_ini[0] + cada, t_fin + (t_fin - t_ini[0]))
            cola = round((t_ini[0] - llegada) * 1000)
            dur = round((t_fin - t_ini[0]) * 1000)
            c.marcar(id_, parte, res, llegada, final, nav, cola=cola, via="ws", disp=disp)
            await _enviar(
                ws,
                {
                    "t": "res",
                    "parte": parte,
                    "n": e.trozos,
                    "desde": desde,
                    "gen": gen,
                    "final": final,
                    "cola": cola,
                    "pasada": dur,
                    "r": res,
                },
            )
            parte += 1
            if final:
                return
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        lector.cancel()
        await _cerrar(ws, 1000)


def _estado(e: _Estado, texto: str) -> None:
    try:
        m = json.loads(texto)
    except ValueError:
        return
    if not isinstance(m, dict):
        return
    if m.get("t") == "fin":
        e.fin = True
    elif m.get("t") == "est":
        d = m.get("desde")
        if isinstance(d, int | float) and 0 <= d < 1e7:
            e.desde = float(d)
        g = m.get("gen")
        if isinstance(g, int):
            e.gen = g
        i = m.get("idioma")
        e.idioma = i if isinstance(i, str) and len(i) <= 8 else None
        nav = m.get("nav")
        if isinstance(nav, str) and len(nav) <= NAV_MAX:
            e.nav = nav


async def _enviar(ws: WebSocket, msg: dict[str, Any]) -> None:
    if ws.application_state == WebSocketState.CONNECTED:
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            await ws.send_text(json.dumps(msg, ensure_ascii=False, separators=(",", ":")))


async def _cerrar(ws: WebSocket, code: int) -> None:
    if ws.application_state == WebSocketState.CONNECTED:
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            await ws.close(code=code)
