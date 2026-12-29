"""Un Qwen Omni de mentira que habla el protocolo de DashScope por WebSocket, para recorrer una
instalación limpia sin clave ni gasto. No es Qwen: comprueba la app, no al proveedor.

Uso: python nube_qwen.py <puerto> <registro.jsonl>. El registro apunta la hora de cada conexión y
cuánto audio llegó; nunca el audio ni la clave."""

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from websockets.asyncio.server import ServerConnection, serve

PUERTO, REGISTRO = int(sys.argv[1]), Path(sys.argv[2])
Paso = tuple[str, Any]
GUION: list[Paso] = [
    ("persona", "Encarga revisar la portada."),
    ("herramienta", ("encargar", {"proyecto": "demo", "encargo": "Revisar la portada de la web"})),
    ("voz", "Hecho, lo encargo."),
    ("persona", "Elige la segunda opción."),
    ("herramienta", ("mazo", {"accion": "elegir", "opcion": 2})),
    ("voz", "Elijo Azul."),
    ("persona", "Descarta la que queda."),
    ("herramienta", ("mazo", {"accion": "descartar"})),
    ("voz", "¿La descarto?"),
    ("persona", "Sí, descártala."),
    ("herramienta", ("mazo", {"accion": "confirmar"})),
    ("voz", "Listo."),
]


def apuntar(**datos: Any) -> None:
    with REGISTRO.open("a") as f:
        f.write(json.dumps({"t": round(time.time(), 3), **datos}, ensure_ascii=False) + "\n")


async def atender(ws: ServerConnection) -> None:
    apuntar(que="conexion")
    await ws.send(json.dumps({"type": "session.created"}))
    audio, salidas = [0], asyncio.Queue[str]()

    async def leer() -> None:
        async for crudo in ws:
            m = json.loads(crudo)
            if m.get("type") == "session.update":
                await ws.send(json.dumps({"type": "session.updated"}))
                asyncio.get_running_loop().create_task(guion())
            elif m.get("type") == "input_audio_buffer.append":
                audio[0] += len(m.get("audio") or "")
            elif (m.get("item") or {}).get("type") == "function_call_output":
                await salidas.put(m["item"]["output"])

    async def guion() -> None:
        for n, (que, valor) in enumerate(GUION):
            await asyncio.sleep(1)
            if que == "persona":
                tipo = "conversation.item.input_audio_transcription.completed"
                await ws.send(json.dumps({"type": tipo, "transcript": valor}))
                await ws.send(json.dumps({"type": "input_audio_buffer.speech_stopped"}))
            elif que == "voz":
                ev = {"type": "response.audio_transcript.delta", "delta": valor}
                await ws.send(json.dumps(ev))
                uso = {
                    "input_tokens_details": {"audio_tokens": 100, "text_tokens": 50},
                    "output_tokens_details": {"audio_tokens": 80, "text_tokens": 10},
                }
                await ws.send(json.dumps({"type": "response.done", "response": {"usage": uso}}))
            else:
                nombre, args = valor
                ev = {
                    "type": "response.function_call_arguments.done",
                    "call_id": f"c{n}",
                    "name": nombre,
                    "arguments": json.dumps(args),
                }
                await ws.send(json.dumps(ev))
                salida = await asyncio.wait_for(salidas.get(), 30)
                apuntar(que="herramienta", nombre=nombre, salida=salida[:200])

    try:
        await leer()
    finally:
        apuntar(que="fin", audio_base64=audio[0])


async def main() -> None:
    async with serve(atender, "127.0.0.1", PUERTO):
        await asyncio.get_running_loop().create_future()


asyncio.run(main())
