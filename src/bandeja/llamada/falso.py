"""El motor `falso` de la llamada: una voz de guion para probar sin clave ni nube.

`emitir` guarda el setup con un ticket de un solo uso, y `puente` es un WebSocket local que habla
con el navegador en el formato de Gemini Live (`setupComplete`, transcripciones, `toolCall`,
`usageMetadata`, `turnComplete`) siguiendo un guion. Es el mismo truco que el puente de Qwen: la
web no sabe con quién habla. Sirve para probar la pantalla de la llamada, que `encargar` cree una
tarea y que el registro de llamadas la muestre, con un micro falso.

Solo existe si se pide: `BANDEJA_LLAMADA_FALSA=1` o `[ext.llamada] falsos = true`. No sale en la
tarjeta de «configurar al usar» de nadie.

Un guion es una lista de pasos:
- `{"usuario": "texto"}`: lo que «dice» la persona (transcripción de entrada);
- `{"asistente": "texto"}`: lo que responde la voz (transcripción, audio y fin de turno);
- `{"herramienta": "encargar", "args": {…}}`: una llamada a herramienta; el puente espera la
  `toolResponse` del navegador (o `RESPUESTA_S`) antes del paso siguiente;
- `{"pausa": 0.5}`: segundos de espera.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from bandeja import i18n
from bandeja.extensiones import Proveedor
from bandeja.llamada.motor import CAPACIDAD, USO_CAMPOS, coste_con
from bandeja.llamada.tickets import Tickets

if TYPE_CHECKING:
    from bandeja.config import Config

ID = "falso"
MODELO = "falso-live"
VOZ = "falsa"
RUTA_WS = "/api/llamada/live/falso"
ENV = "BANDEJA_LLAMADA_FALSA"
TICKET_S = 60
TICKETS_MAX = 50
SETUP_ESPERA_S = 2.0  # lo que se espera al primer mensaje del navegador antes de seguir
RESPUESTA_S = 5.0  # lo que se espera a la `toolResponse` de una herramienta
SESION_MAX_S = 600
PRECIOS_USD_M_TOKENS = dict.fromkeys(USO_CAMPOS, 0.0)
# Un trozo de audio PCM de 24 kHz en silencio (0,1 s): la web lo reproduce sin sonido.
AUDIO_SILENCIO = base64.b64encode(bytes(4800)).decode("ascii")

Paso = Mapping[str, Any]
_TICKETS = Tickets(TICKET_S, TICKETS_MAX)


def habilitado(cfg: Config | None) -> bool:
    """Solo se ofrece con `BANDEJA_LLAMADA_FALSA=1` o `[ext.llamada] falsos = true`."""
    if os.environ.get(ENV) == "1":
        return True
    if cfg is None:
        return False
    return cfg.ext.get("llamada", {}).get("falsos") is True


def emitir_ticket(setup: Mapping[str, Any]) -> str:
    return _TICKETS.emitir(dict(setup))


def canjear_ticket(ticket: str) -> dict[str, Any] | None:
    """El setup de un ticket vivo (una sola vez), o `None`."""
    return _TICKETS.canjear(ticket)


def _proyecto(setup: Mapping[str, Any]) -> str:
    """El primer proyecto que `encargar` ofrece en el setup (el guion lo encarga ahí)."""
    for bloque in setup.get("tools") or []:
        for d in bloque.get("functionDeclarations") or []:
            if d.get("name") == "encargar":
                opciones = d["parameters"]["properties"]["proyecto"].get("enum") or []
                if opciones:
                    return str(opciones[0])
    return "proyecto-a"


def guion_por_defecto(setup: Mapping[str, Any]) -> list[Paso]:
    """Saluda, la persona encarga un trabajo, la voz llama a `encargar` y lo confirma."""
    return [
        {"asistente": i18n.t("Hola, soy la voz de prueba. ¿Qué necesitas?")},
        {"usuario": i18n.t("Encarga revisar la landing.")},
        {
            "herramienta": "encargar",
            "args": {"proyecto": _proyecto(setup), "encargo": i18n.t("Revisar la landing")},
        },
        {"asistente": i18n.t("Hecho, ya lo he encargado.")},
    ]


def uso_gemini(
    entrada_audio: int = 0, entrada_texto: int = 0, salida_audio: int = 0, salida_texto: int = 0
) -> dict[str, Any]:
    """Un `usageMetadata` de Gemini Live con el desglose por modalidad."""
    return {
        "promptTokensDetails": [
            {"modality": "AUDIO", "tokenCount": entrada_audio},
            {"modality": "TEXT", "tokenCount": entrada_texto},
        ],
        "responseTokensDetails": [
            {"modality": "AUDIO", "tokenCount": salida_audio},
            {"modality": "TEXT", "tokenCount": salida_texto},
        ],
    }


class MotorFalso:
    """El motor de guion. `recibidos` guarda lo que mandó el navegador (para los tests)."""

    id = ID
    modelo = MODELO
    voz = VOZ

    def __init__(self, conf: Mapping[str, Any] | None = None) -> None:
        guion = (conf or {}).get("guion")
        self.guion: Sequence[Paso] | None = guion if isinstance(guion, list) else None
        self.pausa_s = float((conf or {}).get("pausa_s") or 0)
        self.recibidos: list[dict[str, Any]] = []
        self.puente = self._puente

    def emitir(self, clave: str, setup: Mapping[str, Any], ahora: datetime) -> dict[str, Any]:
        """Sin nada que pedir fuera: ticket de un solo uso para abrir `RUTA_WS`."""
        return {
            "token": emitir_ticket(setup),
            "modelo": MODELO,
            "ws": RUTA_WS,
            "expira": (ahora.astimezone(UTC) + timedelta(seconds=TICKET_S)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
        }

    def precios(self) -> Mapping[str, float]:
        return PRECIOS_USD_M_TOKENS

    def coste_usd(self, uso: Mapping[str, int]) -> float:
        return coste_con(PRECIOS_USD_M_TOKENS, uso)

    async def _puente(self, navegador: Any, setup: Mapping[str, Any], clave: str) -> None:
        entrada: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        async def leer() -> None:
            while True:
                mensaje = await navegador.receive()
                if mensaje.get("type") == "websocket.disconnect":
                    await entrada.put(None)
                    return
                crudo = mensaje.get("text")
                if crudo is None and mensaje.get("bytes"):
                    crudo = mensaje["bytes"].decode("utf-8", "replace")
                try:
                    m = json.loads(crudo or "")
                except ValueError:
                    continue
                if isinstance(m, dict):
                    self.recibidos.append(m)
                    await entrada.put(m)

        async def enviar(m: Mapping[str, Any]) -> None:
            await navegador.send_text(json.dumps(m, ensure_ascii=False))

        lector = asyncio.ensure_future(leer())
        try:
            with contextlib.suppress(TimeoutError):  # el navegador manda su setup; si no, se sigue
                await asyncio.wait_for(entrada.get(), SETUP_ESPERA_S)
            await enviar({"setupComplete": {}})
            guion = self.guion if self.guion is not None else guion_por_defecto(setup)
            for n, paso in enumerate(guion):
                if not await self._paso(n, paso, entrada, enviar):
                    return
            # Fin del guion: la llamada sigue abierta hasta que la persona cuelgue.
            with contextlib.suppress(TimeoutError):
                while await asyncio.wait_for(entrada.get(), SESION_MAX_S) is not None:
                    pass
        finally:
            lector.cancel()
            with contextlib.suppress(Exception):  # ya estaba cerrado
                await navegador.close(code=1000)

    async def _paso(
        self,
        n: int,
        paso: Paso,
        entrada: asyncio.Queue[dict[str, Any] | None],
        enviar: Any,
    ) -> bool:
        """Un paso del guion; False si el navegador colgó."""
        if self.pausa_s:
            await asyncio.sleep(self.pausa_s)
        if "pausa" in paso:
            await asyncio.sleep(float(paso["pausa"]))
        elif "usuario" in paso:
            await enviar({"serverContent": {"inputTranscription": {"text": str(paso["usuario"])}}})
            await enviar({"voiceActivity": {"voiceActivityType": "ACTIVITY_END"}})
        elif "asistente" in paso:
            texto = str(paso["asistente"])
            await enviar({"serverContent": {"outputTranscription": {"text": texto}}})
            audio = {"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": AUDIO_SILENCIO}}
            await enviar({"serverContent": {"modelTurn": {"parts": [audio]}}})
            await enviar({"usageMetadata": uso_gemini(50, 10, 120, len(texto))})
            await enviar({"serverContent": {"turnComplete": True}})
        elif "herramienta" in paso:
            id = f"falso-{n}"
            await enviar(
                {
                    "toolCall": {
                        "functionCalls": [
                            {
                                "id": id,
                                "name": str(paso["herramienta"]),
                                "args": dict(paso.get("args") or {}),
                            }
                        ]
                    }
                }
            )
            return await self._esperar_respuesta(id, entrada)
        return True

    async def _esperar_respuesta(
        self, id: str, entrada: asyncio.Queue[dict[str, Any] | None]
    ) -> bool:
        """Espera la `toolResponse` de la herramienta `id`; False si el navegador colgó."""
        try:
            async with asyncio.timeout(RESPUESTA_S):
                while True:
                    m = await entrada.get()
                    if m is None:
                        return False
                    respuestas = (m.get("toolResponse") or {}).get("functionResponses") or []
                    if any(r.get("id") == id for r in respuestas if isinstance(r, dict)):
                        return True
        except TimeoutError:
            return True  # sin respuesta, el guion sigue (la web siempre contesta)


def proveedor() -> Proveedor:
    """El proveedor `llamada/falso`: sin clave, fuera de la tarjeta de «configurar al usar»."""
    return Proveedor(
        id=ID,
        nombre=i18n.t("Voz de prueba"),
        capacidad=CAPACIDAD,
        crear=MotorFalso,
        tipo="local",
        descripcion=i18n.t("Una voz de guion para probar sin clave ni nube."),
        en_tarjeta=False,
    )
