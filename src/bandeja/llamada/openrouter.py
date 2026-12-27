"""La llamada de la Bandeja con un modelo de voz de OpenRouter en directo (alfa).

OpenRouter pide la clave en la cabecera del WebSocket, que un navegador no puede poner: el núcleo
hace de puente (como con Qwen). El navegador habla el formato de mensajes de Gemini Live; aquí se
traduce al de OpenAI Realtime, que es el de sus modelos de voz. El modelo lo elige la persona entre
los de `GET /api/alpha/realtime/models`; como cada uno cobra a su manera (por token o por minuto),
el gasto no se calcula: se guarda el que informa OpenRouter (`openrouter.session.cost`).

Fuente (leída el 2026-12-24): https://openrouter.ai/docs/guides/overview/multimodal/realtime. Es
una alfa: eventos, modelos y precios pueden cambiar sin aviso. Sin probar contra el servicio real.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import sys
import time
import urllib.request
from array import array
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from bandeja import i18n
from bandeja.llamada.motor import Puente
from bandeja.llamada.puente import abrir, tender
from bandeja.llamada.qwen import NOTA_SIN_BUSQUEDA, SILENCIO_FIN_TURNO_MS, _esquema, _uso_gemini
from bandeja.llamada.tickets import Tickets

ID = "openrouter"  # el motor
INTEGRACION = "openrouter-voz"  # su fila en Integraciones (la de «openrouter» es la de imágenes)
PREFIJO = "openrouter:"  # el `motor` del registro de llamadas: `openrouter:<modelo>`
RUTA_WS = "/api/llamada/live/openrouter"
URL_BASE = "wss://openrouter.ai/api/alpha/realtime"
URL_MODELOS = "https://openrouter.ai/api/alpha/realtime/models"
MODELO = "openai/gpt-realtime-2.1-mini"
ENTRADA_HZ = 24000  # lo que aceptan todos los modelos; el navegador manda 16000
TICKET_S = 60
TICKETS_MAX = 50
SESION_MAX_S = 1800  # OpenRouter corta a los 30 min
LISTO_SIN_AVISO_S = 4.0
REINTENTOS_SETUP = 3
CACHE_MODELOS_S = 600
CACHE_FALLO_S = 30
TIMEOUT_MODELOS_S = 5


# --- la lista de modelos ----------


def pedir_modelos(clave: str) -> list[Any]:
    """`data` de la lista de modelos en directo que la clave puede usar."""
    peticion = urllib.request.Request(URL_MODELOS, headers={"Authorization": f"Bearer {clave}"})
    with urllib.request.urlopen(peticion, timeout=TIMEOUT_MODELOS_S) as respuesta:
        leido = json.loads(respuesta.read().decode("utf-8"))
    datos = leido.get("data") if isinstance(leido, dict) else None
    return datos if isinstance(datos, list) else []


def _tipos(valor: Any) -> set[str]:
    return {
        str(x.get("type") if isinstance(x, dict) else x)
        for x in (valor if isinstance(valor, list) else [])
    }


def de_conversacion(datos: list[Any]) -> dict[str, str]:
    """`{id: nombre}` de los modelos con los que se puede hablar: oyen, contestan con voz y usan
    los eventos de OpenAI Realtime (fuera quedan los que solo transcriben o leen texto y los de
    protocolo propio, como GPT-Live)."""
    out: dict[str, str] = {}
    for m in datos:
        if not isinstance(m, dict) or not isinstance(m.get("id"), str):
            continue
        puntos = m.get("endpoints") or []
        if (
            "audio" in _tipos(m.get("input_modalities"))
            and "audio" in _tipos(m.get("output_modalities"))
            and any(
                isinstance(p, dict) and p.get("event_schema") == "openai_realtime" for p in puntos
            )
        ):
            out[m["id"]] = str(m.get("name") or m["id"])
    return out


_CACHE: dict[str, tuple[float, dict[str, str]]] = {}


def modelos(clave: str, *, pedir: Callable[[str], list[Any]] | None = None) -> dict[str, str]:
    """La lista para elegir, con caché; vacía si OpenRouter no contesta."""
    huella = hashlib.sha256(clave.encode()).hexdigest()
    hecho = _CACHE.get(huella)
    if hecho is not None and hecho[0] > time.monotonic():
        return hecho[1]
    try:
        lista, dura = de_conversacion((pedir or pedir_modelos)(clave)), CACHE_MODELOS_S
    except (OSError, ValueError):
        lista, dura = {}, CACHE_FALLO_S
    _CACHE[huella] = (time.monotonic() + dura, lista)
    return lista


def probar(clave: str) -> str:
    """«Probar» de Integraciones: pedir la lista valida la clave sin gastar ni mandar datos."""
    try:
        lista = de_conversacion(pedir_modelos(clave))
    except (OSError, ValueError) as exc:  # 401, 403, red…
        raise ValueError(
            str(exc).replace(clave, "…")[:300] or i18n.t("no se pudo conectar")
        ) from exc
    if not lista:
        raise ValueError(i18n.t("Esta clave no tiene ningún modelo de voz en directo."))
    return i18n.t("{0} modelos de voz disponibles.").format(len(lista))


# --- el setup de Gemini → `session.update` ----------


def session_update(cfg: Mapping[str, Any], modelo: str) -> dict[str, Any]:
    """El `session.update` equivalente al setup bloqueado. Cada modelo tiene su voz; no se elige.
    La transcripción de lo que dice la persona se pide como la acepta cada familia."""
    partes = (cfg.get("systemInstruction") or {}).get("parts") or [{}]
    herramientas = [
        {
            "type": "function",
            "name": d["name"],
            "description": d.get("description", ""),
            "parameters": _esquema(d.get("parameters") or {"type": "object"}),
        }
        for bloque in cfg.get("tools") or []
        for d in bloque.get("functionDeclarations") or []
    ]
    entrada: dict[str, Any] = {
        "format": {"type": "audio/pcm", "rate": ENTRADA_HZ},
        "turn_detection": {"type": "server_vad", "silence_duration_ms": SILENCIO_FIN_TURNO_MS},
    }
    # Qwen, Azure y Fish rechazan cualquier transcripción durante la alfa.
    if not modelo.startswith(("qwen/", "microsoft/", "fish-audio/")):
        entrada["transcription"] = (
            {"model": "gpt-transcribe"} if modelo.startswith("openai/") else {}
        )
    return {
        "type": "session.update",
        "session": {
            "type": "realtime",
            "instructions": str(partes[0].get("text", "")) + NOTA_SIN_BUSQUEDA,
            "output_modalities": ["audio"],
            "audio": {
                "input": entrada,
                "output": {"format": {"type": "audio/pcm", "rate": 24000}},
            },
            "tools": herramientas,
        },
    }


class Remuestreo:
    """PCM16 mono de 16 kHz a 24 kHz (interpolación lineal), trozo a trozo sin saltos."""

    def __init__(self) -> None:
        self.anterior: int | None = None
        self.pos = 0  # en tercios de muestra de entrada, desde `anterior`

    def __call__(self, b64: str) -> str:
        crudo = base64.b64decode(b64)
        entrada = array("h", crudo[: len(crudo) // 2 * 2])
        if sys.byteorder == "big":
            entrada.byteswap()
        if not entrada:
            return ""
        buf = array("h", [] if self.anterior is None else [self.anterior]) + entrada
        salida = array("h")
        fin = 3 * (len(buf) - 1)
        while self.pos < fin:
            i, f = divmod(self.pos, 3)
            salida.append((buf[i] * (3 - f) + buf[i + 1] * f) // 3)
            self.pos += 2
        self.pos -= fin
        self.anterior = buf[-1]
        if sys.byteorder == "big":
            salida.byteswap()
        return base64.b64encode(salida.tobytes()).decode()


def _sin_campo(update: dict[str, Any], ruta: str) -> bool:
    """Quita `session.audio.input.transcription` (o la ruta que nombre el error)."""
    *camino, ultimo = ruta.split(".")
    if camino[:1] != ["session"]:
        camino = ["session", *camino]
    nodo: Any = update
    for parte in camino:
        nodo = nodo.get(parte) if isinstance(nodo, dict) else None
    if not isinstance(nodo, dict) or ultimo not in nodo or ultimo == "instructions":
        return False
    del nodo[ultimo]
    return True


class Traductor:
    """Un lado y otro de una conexión. Sin red: recibe un mensaje y devuelve los del otro lado."""

    def __init__(
        self,
        inicial: Mapping[str, Any],
        modelo: str,
        al_coste: Callable[[float], None] | None = None,
    ) -> None:
        self.update = copy.deepcopy(dict(inicial))
        self.al_coste = al_coste
        # Gemini no bloquea con las herramientas ni admite `response.create` tras ellas.
        self.google = modelo.startswith("google/")
        self.listo = False
        self.reintentos = 0
        self.generando = False
        self.por_respuesta: dict[str, list[dict[str, Any]]] = {}  # aún sin `response.done`
        self.pendientes: set[str] = set()  # herramientas pedidas sin resultado
        self.turno_nuevo = False  # la persona volvió a hablar mientras corría la herramienta
        self.remuestrear = Remuestreo()

    # navegador (formato Gemini) → OpenRouter
    def a_nube(self, m: Any) -> list[dict[str, Any]]:
        if not isinstance(m, dict):
            return []
        ri = m.get("realtimeInput")
        if isinstance(ri, dict):
            audio = ri.get("audio")
            if isinstance(audio, dict) and isinstance(audio.get("data"), str):
                try:
                    datos = self.remuestrear(audio["data"])
                except ValueError:
                    return []
                return [{"type": "input_audio_buffer.append", "audio": datos}] if datos else []
            texto = ri.get("text")
            if isinstance(texto, str) and texto:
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
        if not isinstance(tr, dict):
            return []
        salida: list[dict[str, Any]] = []
        for fr in tr.get("functionResponses") or []:
            if not isinstance(fr, dict):
                continue
            resp = fr.get("response")
            resultado = resp.get("result", "") if isinstance(resp, dict) else resp
            id = str(fr.get("id", ""))
            self.pendientes.discard(id)
            salida.append(
                {
                    "type": "conversation.item.create",
                    "item": {
                        "type": "function_call_output",
                        "call_id": id,
                        "output": str(resultado if resultado is not None else ""),
                    },
                }
            )
        if salida and not self.google and not self.pendientes and not self.turno_nuevo:
            salida.append({"type": "response.create"})
        return salida

    def _pedir(self, llamadas: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.pendientes.update(x["id"] for x in llamadas)
        self.turno_nuevo = False
        return [{"toolCall": {"functionCalls": llamadas}}] if llamadas else []

    def _error(self, e: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        codigo, param = str(e.get("code") or ""), str(e.get("param") or "")
        # Un aviso de que ignora un ajuste no cambia nada; ya en llamada, ningún error suelto la
        # tira (los que la acaban cierran la conexión).
        if self.listo or codigo == "session_option_ignored":
            return [], []
        # Un campo que este modelo no admite tira el `session.update` entero: se manda sin él.
        rechazado = codigo in ("unsupported_option", "unpriced_option", "unknown_parameter")
        if rechazado and self.reintentos < REINTENTOS_SETUP and _sin_campo(self.update, param):
            self.reintentos += 1
            return [copy.deepcopy(self.update)], []
        raise RuntimeError(str(e.get("message") or codigo or i18n.t("error de OpenRouter"))[:200])

    # OpenRouter → navegador (formato Gemini)
    def de_nube(self, ev: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        tipo = ev.get("type") if isinstance(ev, dict) else None
        if tipo == "error":
            return self._error(ev.get("error") or {})
        if tipo == "openrouter.session.cost":
            coste = ev.get("cost_dollars")
            if self.al_coste is not None and isinstance(coste, (int, float)) and coste >= 0:
                self.al_coste(float(coste))
            return [], []
        return [], self._de_nube(str(tipo), ev)

    def _de_nube(self, tipo: str, ev: Mapping[str, Any]) -> list[dict[str, Any]]:
        if tipo == "session.updated":
            if self.listo:
                return []
            self.listo = True
            return [{"setupComplete": {}}]
        if tipo in ("response.output_audio.delta", "response.audio.delta"):
            self.generando = True
            parte = {"mimeType": "audio/pcm;rate=24000", "data": ev.get("delta", "")}
            return [{"serverContent": {"modelTurn": {"parts": [{"inlineData": parte}]}}}]
        if tipo in ("response.output_audio_transcript.delta", "response.audio_transcript.delta"):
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
            self.turno_nuevo = True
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
            llamada = {
                "id": str(ev.get("call_id", "")),
                "name": str(ev.get("name", "")),
                "args": args if isinstance(args, dict) else {},
            }
            if self.google:
                return self._pedir([llamada])
            # El resto: solo se ejecuta si la respuesta acaba bien (una cortada no hace nada).
            self.por_respuesta.setdefault(str(ev.get("response_id", "")), []).append(llamada)
            return []
        if tipo == "response.done":
            self.generando = False
            respuesta = ev.get("response") or {}
            llamadas = self.por_respuesta.pop(str(respuesta.get("id", "")), None)
            if llamadas is None:
                llamadas = self.por_respuesta.pop("", [])
            salida: list[dict[str, Any]] = []
            uso = respuesta.get("usage")
            if isinstance(uso, dict):
                salida.append({"usageMetadata": _uso_gemini(uso)})
            if respuesta.get("status", "completed") == "completed":
                salida += self._pedir(llamadas)
            salida.append({"serverContent": {"turnComplete": True}})
            return salida
        return []


# --- tickets y puente ----------

_TICKETS = Tickets(TICKET_S, TICKETS_MAX)


def emitir_ticket(cfg: dict[str, Any], *, reloj: Callable[[], float] = time.monotonic) -> str:
    """Guarda `{setup, modelo, llamada}` y devuelve un ticket de un solo uso (60 s)."""
    return _TICKETS.emitir(cfg, reloj=reloj)


def canjear_ticket(
    ticket: str, *, reloj: Callable[[], float] = time.monotonic
) -> dict[str, Any] | None:
    return _TICKETS.canjear(ticket, reloj=reloj)


async def puente(
    navegador: Any,
    setup: Mapping[str, Any],
    clave: str,
    *,
    modelo: str,
    al_coste: Callable[[float], None] | None = None,
    conectar: Any = None,
    vigente: Callable[[], bool] | None = None,
) -> None:
    """Pasa mensajes entre el navegador y OpenRouter hasta que uno cierre."""
    inicial = session_update(setup, modelo)
    await tender(
        navegador,
        (conectar or abrir)(f"{URL_BASE}?model={modelo}", {"Authorization": f"Bearer {clave}"}),
        inicial,
        Traductor(inicial, modelo, al_coste),
        clave=clave,
        sesion_max_s=SESION_MAX_S,
        listo_sin_aviso_s=LISTO_SIN_AVISO_S,
        vigente=vigente,
    )


class MotorOpenRouter:
    """El motor `openrouter`, con el modelo que la persona eligió en Integraciones."""

    id = ID
    voz = "predeterminada"  # la de cada modelo

    def __init__(self, conf: Mapping[str, Any] | None = None) -> None:
        self.modelo: str = str((conf or {}).get("modelo") or MODELO)
        self.puente: Puente | None = self._puente

    async def _puente(self, navegador: Any, setup: Mapping[str, Any], clave: str) -> None:
        await puente(navegador, setup, clave, modelo=self.modelo)

    def emitir(self, clave: str, setup: Mapping[str, Any], ahora: datetime) -> dict[str, Any]:
        ticket = emitir_ticket({"setup": dict(setup), "modelo": self.modelo, "llamada": None})
        return self.respuesta(ticket, ahora)

    def respuesta(self, ticket: str, ahora: datetime) -> dict[str, Any]:
        expira = ahora.astimezone(UTC) + timedelta(seconds=TICKET_S)
        return {
            "token": ticket,
            "modelo": self.modelo,
            "ws": RUTA_WS,
            "expira": expira.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

    def precios(self) -> Mapping[str, float]:
        return {}  # cada modelo cobra a su manera: manda el coste que informa OpenRouter

    def coste_usd(self, uso: Mapping[str, int]) -> float:
        return 0.0
