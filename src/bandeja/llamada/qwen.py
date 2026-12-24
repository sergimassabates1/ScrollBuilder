"""La llamada de la Bandeja con Qwen Omni Realtime (Alibaba Cloud Model Studio).

Gemini Live admite un token efímero y el navegador habla directo con Google. DashScope solo acepta
la clave en la cabecera `Authorization` del WebSocket, que un navegador no puede poner: el núcleo
hace de puente. El navegador abre `GET /api/llamada/live/qwen?ticket=…` (ticket de un solo uso que
emite `POST /api/llamada/live/token` con `modelo: "qwen"`) y el núcleo abre la conexión con
DashScope con la clave.

Para no duplicar los ~1.200 líneas de la web de la llamada, el puente habla con el navegador **en el
formato de mensajes de Gemini Live** (`setupComplete`, `serverContent`, `toolCall`,
`usageMetadata`…) y con DashScope en el suyo. Las dos traducciones son funciones puras
(`Traductor`), probadas sin red.

Fuentes (leídas el 2026-12-09): help.aliyun.com/en/model-studio/{client-events,server-events,
omni-realtime-interaction-process} y alibabacloud.com/help/en/model-studio/{realtime,model-pricing}.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from bandeja.llamada.motor import Puente, coste_con
from bandeja.llamada.tickets import Tickets

ID = "qwen"
RUTA_WS = "/api/llamada/live/qwen"
MODELO = "qwen3.5-omni-flash-realtime"
# Los dos modelos de la lista; la web solo elige entre Gemini y «qwen», y el modelo de Qwen se
# cambia aquí o con BANDEJA_QWEN_MODELO sin tocar la web (SB_QWEN_MODELO, el nombre de antes, se
# sigue aceptando).
MODELOS_QWEN = ("qwen3.5-omni-flash-realtime", "qwen3.5-omni-plus-realtime")
URL_BASE = "wss://dashscope-intl.aliyuncs.com/api-ws/v1/realtime"  # Singapur (internacional)
VOZ = "Bodega"  # «un hombre español cálido y entusiasta» (omni-voice-list); la de Gemini es Puck
SILENCIO_FIN_TURNO_MS = 1200  # el mismo fin de turno que Gemini; rango de Qwen 200-6000
TICKET_S = 60
TICKETS_MAX = 50
SESION_MAX_S = 7200  # Qwen corta a los 120 min
TIMEOUT_CONEXION_S = 15

# Precios de la página de Alibaba Cloud (2026-12-09), endpoint internacional, dólares por millón de
# tokens. La familia Qwen3.5-Omni-Realtime solo cobra el audio de salida: el texto no se factura.
PRECIOS_USD_M_TOKENS = {
    "qwen3.5-omni-flash-realtime": {
        "entrada_audio": 4.5,
        "entrada_texto": 0.55,
        "salida_audio": 17.7,
        "salida_texto": 0.0,
    },
    "qwen3.5-omni-plus-realtime": {
        "entrada_audio": 16.5,
        "entrada_texto": 2.1,
        "salida_audio": 62.0,
        "salida_texto": 0.0,
    },
}

NOTA_SIN_BUSQUEDA = (
    "\nEn esta llamada no tienes búsqueda en Google: para datos del mundo dilo o encárgalo."
)


def _entorno(nombre: str) -> str:
    """`BANDEJA_QWEN_<nombre>`; si no está, el nombre de antes (`SB_QWEN_<nombre>`)."""
    return (
        os.environ.get(f"BANDEJA_QWEN_{nombre}", "").strip()
        or os.environ.get(f"SB_QWEN_{nombre}", "").strip()
    )


def modelo() -> str:
    elegido = _entorno("MODELO")
    return elegido if elegido in MODELOS_QWEN else MODELO


def url(nombre: str | None = None) -> str:
    base = _entorno("WS") or URL_BASE
    return f"{base}?model={nombre or modelo()}"


def precios(nombre: str | None = None) -> dict[str, float]:
    return PRECIOS_USD_M_TOKENS.get(nombre or modelo(), PRECIOS_USD_M_TOKENS[MODELO])


# --- el setup de Gemini → `session.update` de Qwen ----------


def _esquema(valor: Any) -> Any:
    """El esquema de una herramienta de Gemini (`"type": "OBJECT"`) en JSON Schema normal."""
    if isinstance(valor, dict):
        return {
            k: (v.lower() if k == "type" and isinstance(v, str) else _esquema(v))
            for k, v in valor.items()
        }
    if isinstance(valor, list):
        return [_esquema(v) for v in valor]
    return valor


def session_update(cfg: dict[str, Any]) -> dict[str, Any]:
    """El `session.update` equivalente al setup bloqueado de Gemini (instrucciones y herramientas).

    La búsqueda web de Qwen (`enable_search`) no se puede activar con herramientas: se pierde la
    búsqueda de Google y se avisa a la voz en las instrucciones.
    """
    partes = (cfg.get("systemInstruction") or {}).get("parts") or [{}]
    instrucciones = str(partes[0].get("text", "")) + NOTA_SIN_BUSQUEDA
    herramientas = []
    for bloque in cfg.get("tools") or []:
        for d in bloque.get("functionDeclarations") or []:
            herramientas.append(
                {
                    "type": "function",
                    "function": {
                        "name": d["name"],
                        "description": d.get("description", ""),
                        "parameters": _esquema(d.get("parameters") or {"type": "object"}),
                    },
                }
            )
    return {
        "type": "session.update",
        "session": {
            "modalities": ["text", "audio"],
            "voice": VOZ,
            "instructions": instrucciones,
            "input_audio_transcription": {"model": "qwen3-asr-flash-realtime"},
            "turn_detection": {
                "type": "server_vad",
                "threshold": 0.5,
                "silence_duration_ms": SILENCIO_FIN_TURNO_MS,
            },
            "tools": herramientas,
        },
    }


# --- la traducción de mensajes ----------


class Traductor:
    """Un lado y otro de una conexión. Sin red: recibe un mensaje y devuelve los del otro lado."""

    def __init__(self, setup: dict[str, Any]) -> None:
        self.setup = setup
        self.listo = False
        self.generando = False  # la IA está sacando audio (para saber si hubo interrupción)
        self.llamadas: dict[str, str] = {}  # call_id → nombre de la herramienta

    # navegador (formato Gemini) → Qwen
    def a_qwen(self, m: dict[str, Any]) -> list[dict[str, Any]]:
        if not isinstance(m, dict):
            return []
        ri = m.get("realtimeInput")
        if isinstance(ri, dict):
            audio = ri.get("audio")
            if isinstance(audio, dict) and isinstance(audio.get("data"), str):
                return [{"type": "input_audio_buffer.append", "audio": audio["data"]}]
            texto = ri.get("text")
            if isinstance(texto, str) and texto:
                # Qwen no documenta texto de usuario en mitad de la llamada: es el formato de
                # OpenAI Realtime, sin comprobar con Qwen (hay que probarlo con clave).
                return [
                    {
                        "type": "conversation.item.create",
                        "item": {
                            "type": "message",
                            "role": "user",
                            "content": [{"type": "input_text", "text": texto}],
                        },
                    },
                    {"type": "response.create"},
                ]
            return []
        tr = m.get("toolResponse")
        if isinstance(tr, dict):
            salida: list[dict[str, Any]] = []
            for fr in tr.get("functionResponses") or []:
                if not isinstance(fr, dict):
                    continue
                resp = fr.get("response")
                resultado = resp.get("result", "") if isinstance(resp, dict) else resp
                salida.append(
                    {
                        "type": "conversation.item.create",
                        "item": {
                            "type": "function_call_output",
                            "call_id": str(fr.get("id", "")),
                            "output": str(resultado if resultado is not None else ""),
                        },
                    }
                )
            if salida:
                salida.append({"type": "response.create"})
            return salida
        return []

    # Qwen → navegador (formato Gemini)
    def de_qwen(self, ev: dict[str, Any]) -> list[dict[str, Any]]:
        tipo = ev.get("type") if isinstance(ev, dict) else None
        if tipo == "session.updated":
            if self.listo:
                return []
            self.listo = True
            return [{"setupComplete": {}}]
        if tipo == "response.audio.delta":
            self.generando = True
            return [
                {
                    "serverContent": {
                        "modelTurn": {
                            "parts": [
                                {
                                    "inlineData": {
                                        "mimeType": "audio/pcm;rate=24000",
                                        "data": ev.get("delta", ""),
                                    }
                                }
                            ]
                        }
                    }
                }
            ]
        if tipo == "response.audio_transcript.delta":
            texto = ev.get("delta")
            if isinstance(texto, str) and texto:
                return [{"serverContent": {"outputTranscription": {"text": texto}}}]
            return []
        if tipo == "conversation.item.input_audio_transcription.completed":
            texto = ev.get("transcript")
            if isinstance(texto, str) and texto.strip():
                return [{"serverContent": {"inputTranscription": {"text": texto}}}]
            return []
        if tipo == "input_audio_buffer.speech_started":
            if self.generando:
                self.generando = False
                return [{"serverContent": {"interrupted": True}}]
            return []
        if tipo == "input_audio_buffer.speech_stopped":
            return [{"voiceActivity": {"voiceActivityType": "ACTIVITY_END"}}]
        if tipo == "response.function_call_arguments.done":
            try:
                args = json.loads(ev.get("arguments") or "{}")
            except ValueError:
                args = {}
            if not isinstance(args, dict):
                args = {}
            id = str(ev.get("call_id", ""))
            nombre = str(ev.get("name", ""))
            self.llamadas[id] = nombre
            return [{"toolCall": {"functionCalls": [{"id": id, "name": nombre, "args": args}]}}]
        if tipo == "response.done":
            self.generando = False
            salida: list[dict[str, Any]] = []
            uso = (ev.get("response") or {}).get("usage")
            if isinstance(uso, dict):
                salida.append({"usageMetadata": _uso_gemini(uso)})
            # Siempre se cierra el turno: la web suma el uso de cada respuesta al cerrarlo.
            salida.append({"serverContent": {"turnComplete": True}})
            return salida
        return []


def _uso_gemini(uso: dict[str, Any]) -> dict[str, Any]:
    """El `usage` de un `response.done` de Qwen como `usageMetadata` (por modalidad)."""

    def n(valor: Any) -> int:
        return int(valor) if isinstance(valor, (int, float)) and not isinstance(valor, bool) else 0

    ent = uso.get("input_tokens_details") or {}
    sal = uso.get("output_tokens_details") or {}
    # Sin desglose de salida, todo lo que sale es la voz de la llamada.
    salida_audio = n(sal.get("audio_tokens"))
    salida_texto = n(sal.get("text_tokens"))
    if not sal and n(uso.get("output_tokens")):
        salida_audio = n(uso.get("output_tokens"))
    entrada_audio = n(ent.get("audio_tokens"))
    if (
        not ent
    ):  # sin desglose, la entrada se cuenta como audio (lo caro): mejor pasarse que quedarse corto
        entrada_audio = n(uso.get("input_tokens"))
    return {
        "promptTokensDetails": [
            {"modality": "AUDIO", "tokenCount": entrada_audio},
            {"modality": "TEXT", "tokenCount": n(ent.get("text_tokens"))},
        ],
        "responseTokensDetails": [
            {"modality": "AUDIO", "tokenCount": salida_audio},
            {"modality": "TEXT", "tokenCount": salida_texto},
        ],
    }


# --- tickets (el equivalente al token efímero de Gemini) ----------

_TICKETS = Tickets(TICKET_S, TICKETS_MAX)


def emitir_ticket(cfg: dict[str, Any], *, reloj: Callable[[], float] = time.monotonic) -> str:
    """Guarda el setup bloqueado y devuelve un ticket de un solo uso (60 s) para abrir el puente."""
    return _TICKETS.emitir(cfg, reloj=reloj)


def canjear_ticket(
    ticket: str, *, reloj: Callable[[], float] = time.monotonic
) -> dict[str, Any] | None:
    return _TICKETS.canjear(ticket, reloj=reloj)


# --- el puente ----------


async def puente(
    navegador: Any,
    cfg: dict[str, Any],
    clave: str,
    *,
    conectar: Any = None,
    nombre: str | None = None,
) -> None:
    """Pasa mensajes entre el WebSocket del navegador (Starlette) y DashScope hasta que uno cierre.

    `conectar(url, cabeceras)` abre la conexión con DashScope (en los tests, un servidor falso).
    """
    if conectar is None:
        import websockets

        def conectar(u: str, cabeceras: dict[str, str]) -> Any:
            return websockets.connect(
                u,
                additional_headers=cabeceras,
                open_timeout=TIMEOUT_CONEXION_S,
                max_size=8 * 1024 * 1024,
            )

    t = Traductor(cfg)
    try:
        remoto_cm = conectar(url(nombre), {"Authorization": f"Bearer {clave}"})
        async with remoto_cm as remoto:
            await remoto.send(json.dumps(session_update(cfg)))

            async def hacia_qwen() -> None:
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
                        # Hasta `session.updated` no se manda audio (la documentación lo exige).
                        continue
                    for ev in t.a_qwen(m):
                        await remoto.send(json.dumps(ev))

            async def hacia_navegador() -> None:
                async for crudo in remoto:
                    try:
                        ev = json.loads(crudo)
                    except ValueError:
                        continue
                    if ev.get("type") == "error":
                        e = ev.get("error") or {}
                        if (
                            not t.listo
                        ):  # antes de `session.updated` el setup se rechazó: no hay llamada
                            raise RuntimeError(str(e.get("message") or "error de Qwen")[:200])
                        # Ya en llamada, un error (p. ej. un aviso de texto que Qwen no acepta o un
                        # `response.create` con una respuesta en marcha) no tira la llamada entera.
                        continue
                    for m in t.de_qwen(ev):
                        await navegador.send_text(json.dumps(m))

            tareas = [
                asyncio.ensure_future(hacia_qwen()),
                asyncio.ensure_future(hacia_navegador()),
            ]
            hecho, pendientes = await asyncio.wait(
                tareas, timeout=SESION_MAX_S, return_when=asyncio.FIRST_COMPLETED
            )
            for p in pendientes:
                p.cancel()
            for h in hecho:
                exc = h.exception()
                if exc is not None:
                    raise exc
    except Exception as exc:  # red, clave rechazada, error de Qwen…
        motivo = str(exc).replace(clave, "…")[:120] or exc.__class__.__name__
        with contextlib.suppress(Exception):  # ya estaba cerrado
            await navegador.close(code=1011, reason=motivo)
        return
    with contextlib.suppress(Exception):
        await navegador.close(code=1000)


def probar(clave: str) -> str:
    """«Probar» de Integraciones: abrir la conexión con la clave y recibir `session.created`."""
    import websockets.sync.client as cliente

    try:
        with cliente.connect(
            url(),
            additional_headers={"Authorization": f"Bearer {clave}"},
            open_timeout=TIMEOUT_CONEXION_S,
        ) as ws:
            primero = json.loads(ws.recv(timeout=TIMEOUT_CONEXION_S))
    except Exception as exc:  # clave rechazada (401), red, tiempo…
        raise ValueError(str(exc).replace(clave, "…")[:300] or "no se pudo conectar") from exc
    if primero.get("type") == "error":
        mensaje = (primero.get("error") or {}).get("message") or "error de Qwen"
        raise ValueError(str(mensaje).replace(clave, "…")[:300])
    return "Conectado. La voz está lista."


class MotorQwen:
    """El motor `qwen`: el núcleo hace de puente con DashScope (la clave no sale de este equipo y
    el navegador solo recibe un ticket de un solo uso para abrir `RUTA_WS`)."""

    id = ID
    voz = VOZ

    def __init__(self, conf: Mapping[str, Any] | None = None) -> None:
        self.modelo: str = modelo()
        self.puente: Puente | None = self._puente

    async def _puente(self, navegador: Any, setup: Mapping[str, Any], clave: str) -> None:
        await puente(navegador, dict(setup), clave, nombre=self.modelo)

    def emitir(self, clave: str, setup: Mapping[str, Any], ahora: datetime) -> dict[str, Any]:
        """Sin nada que pedir fuera: el setup bloqueado queda aquí con un ticket de un solo uso."""
        return {
            "token": emitir_ticket(dict(setup)),
            "modelo": self.modelo,
            "ws": RUTA_WS,
            "expira": (ahora.astimezone(UTC) + timedelta(seconds=TICKET_S)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
        }

    def precios(self) -> Mapping[str, float]:
        return precios(self.modelo)

    def coste_usd(self, uso: Mapping[str, int]) -> float:
        return coste_con(self.precios(), uso)
