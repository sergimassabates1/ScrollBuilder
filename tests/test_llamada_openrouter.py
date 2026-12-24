"""La llamada con OpenRouter en directo por las rutas de verdad, con un OpenRouter de mentira:
nada sale del equipo."""

import asyncio
import base64
import json
from array import array
from pathlib import Path
from typing import Any

import pytest
from test_llamada_rutas import CLAVE, Mundo

from bandeja.llamada import live, openrouter

MODELOS = [
    {
        "id": "x-ai/grok-voice",
        "name": "Grok Voice",
        "input_modalities": [{"type": "audio"}],
        "output_modalities": [{"type": "audio"}],
        "endpoints": [{"event_schema": "openai_realtime"}],
    },
    {  # solo transcribe: no se puede hablar con él
        "id": "elevenlabs/scribe-v3-live",
        "input_modalities": [{"type": "audio"}],
        "output_modalities": [{"type": "transcription"}],
        "endpoints": [{"event_schema": "scribe"}],
    },
]


class Remoto:
    """OpenRouter de mentira: contesta según lo que recibe."""

    def __init__(self) -> None:
        self.url = ""
        self.cabeceras: dict[str, str] = {}
        self.recibido: list[dict[str, Any]] = []
        self.cola: asyncio.Queue[str] = asyncio.Queue()

    def __call__(self, url: str, cabeceras: dict[str, str]) -> "Remoto":
        self.url, self.cabeceras = url, cabeceras
        return self

    async def __aenter__(self) -> "Remoto":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    def __aiter__(self) -> "Remoto":
        return self

    async def __anext__(self) -> str:
        return await self.cola.get()

    def _decir(self, *eventos: dict[str, Any]) -> None:
        for e in eventos:
            self.cola.put_nowait(json.dumps(e))

    async def send(self, crudo: str) -> None:
        m = json.loads(crudo)
        self.recibido.append(m)
        if m["type"] == "session.update":
            self._decir({"type": "session.updated"})
        elif m["type"] == "input_audio_buffer.append":
            self._decir(
                {
                    "type": "conversation.item.input_audio_transcription.completed",
                    "transcript": "¿Qué tengo pendiente?",
                },
                {
                    "type": "response.function_call_arguments.done",
                    "response_id": "r1",
                    "call_id": "c1",
                    "name": "consultar",
                    "arguments": '{"que": "pendiente"}',
                },
                {"type": "openrouter.session.cost", "cost_dollars": 0.02},
                {"type": "response.done", "response": {"id": "r1", "status": "completed"}},
            )
        elif m["type"] == "response.create":
            self._decir(
                {"type": "response.output_audio_transcript.delta", "delta": "Nada."},
                {"type": "openrouter.session.cost", "cost_dollars": 0.05},
                {"type": "response.done", "response": {"id": "r2", "status": "completed"}},
            )


@pytest.fixture
def mundo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mundo:
    openrouter._CACHE.clear()
    monkeypatch.setattr(openrouter, "pedir_modelos", lambda clave: MODELOS)
    m = Mundo(tmp_path)
    m.entrar()
    return m


def _hasta(ws: Any, clave: str) -> list[dict[str, Any]]:
    """Los mensajes al navegador hasta el primero que traiga `clave` (en `serverContent` o fuera)."""
    vistos: list[dict[str, Any]] = []
    while True:
        m = json.loads(ws.receive_text())
        vistos.append(m)
        if clave in m or clave in m.get("serverContent", {}):
            return vistos


def test_llamada_transcribe_ejecuta_la_herramienta_y_apunta_el_gasto(
    mundo: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si se rompe el puente, la persona habla y no pasa nada, la herramienta no se ejecuta o la
    llamada sale gratis en el tope del mes."""
    remoto = Remoto()
    monkeypatch.setattr(openrouter, "abrir", remoto)
    mundo.clave(openrouter.INTEGRACION, consentimiento=True, modelo="x-ai/grok-voice")
    tok = mundo.token("openrouter").json()
    assert tok["modelo"] == "x-ai/grok-voice"
    with mundo.c.websocket_connect(f"{tok['ws']}?ticket={tok['token']}") as ws:
        _hasta(ws, "setupComplete")
        # 20 ms a 16 kHz (320 muestras) llegan como 20 ms a 24 kHz (480; la última, al siguiente).
        audio = base64.b64encode(array("h", [100] * 320).tobytes()).decode()
        ws.send_text(json.dumps({"realtimeInput": {"audio": {"data": audio}}}))
        antes = _hasta(ws, "turnComplete")
        dicho = [
            m["serverContent"]["inputTranscription"]["text"]
            for m in antes
            if "inputTranscription" in m.get("serverContent", {})
        ]
        assert dicho == ["¿Qué tengo pendiente?"]
        (llamada,) = next(m for m in antes if "toolCall" in m)["toolCall"]["functionCalls"]
        assert (llamada["name"], llamada["args"]) == ("consultar", {"que": "pendiente"})
        hecho = mundo.c.post("/api/llamada/live/consulta", json=llamada["args"]).json()
        respuesta = {"id": "c1", "name": "consultar", "response": {"result": hecho["texto"]}}
        ws.send_text(json.dumps({"toolResponse": {"functionResponses": [respuesta]}}))
        _hasta(ws, "turnComplete")

    assert remoto.url.endswith("/api/alpha/realtime?model=x-ai/grok-voice")
    assert remoto.cabeceras == {"Authorization": f"Bearer {CLAVE}"}
    enviados = {m["type"]: m for m in remoto.recibido}
    assert len(base64.b64decode(enviados["input_audio_buffer.append"]["audio"])) == 2 * 479
    assert enviados["conversation.item.create"]["item"]["output"] == hecho["texto"]

    # Al colgar, el navegador manda sus tokens: no pisan el coste que informó OpenRouter.
    fin = {"llamada": tok["llamada"], "segundos": 12, "uso": {"entrada_audio": 900000}}
    assert mundo.c.post("/api/llamada/live/fin", json=fin).status_code == 200
    doc = mundo.store.get(live.COLECCION, tok["llamada"])
    assert doc is not None
    assert (doc["data"]["motor"], doc["data"]["coste_usd"]) == ("openrouter:x-ai/grok-voice", 0.05)
    filas = mundo.c.get("/api/integraciones").json()["proveedores"]
    fila = next(f for f in filas if f["id"] == openrouter.INTEGRACION)
    assert fila["llamadasMes"] == 1 and fila["gastoMesEur"] > 0
    assert [m["id"] for m in fila["modelos"]] == ["x-ai/grok-voice"]


def test_sin_clave_o_sin_el_si_no_se_abre(mundo: Mundo) -> None:
    """Si se cae la puerta, la voz y el contexto salen hacia OpenRouter sin permiso."""
    r = mundo.token("openrouter")
    assert (r.status_code, r.json()["error"]) == (409, "sin_clave")
    mundo.clave(openrouter.INTEGRACION)
    r = mundo.token("openrouter")
    assert (r.status_code, r.json()["error"]) == (409, "sin_consentimiento")
    assert mundo.store.list(live.COLECCION) == []


def test_un_ajuste_que_el_modelo_no_admite_no_tira_la_llamada() -> None:
    """Si no se reintenta sin el campo, un modelo que no transcribe no deja llamar."""
    inicial = openrouter.session_update({}, "meta/muse-realtime-voice-1.0")
    t = openrouter.Traductor(inicial, "meta/muse-realtime-voice-1.0")
    error = {"type": "error", "error": {"code": "unsupported_option", "param": "session.tools"}}
    (reenvio,), navegador = t.de_nube(error)
    assert "tools" not in reenvio["session"] and "instructions" in reenvio["session"]
    assert navegador == []
    with pytest.raises(RuntimeError):  # lo mismo otra vez: ya no hay qué quitar
        t.de_nube(error)


def test_una_respuesta_cortada_no_ejecuta_la_herramienta() -> None:
    """Si se ejecuta al llegar los argumentos, algo que la persona interrumpió se hace igual."""
    t = openrouter.Traductor({"session": {}}, "openai/gpt-realtime-2.1")
    pedida = {
        "type": "response.function_call_arguments.done",
        "response_id": "r1",
        "call_id": "c1",
        "name": "mazo",
        "arguments": "{}",
    }
    assert t.de_nube(pedida) == ([], [])
    cortada = {"type": "response.done", "response": {"id": "r1", "status": "cancelled"}}
    assert t.de_nube(cortada) == ([], [{"serverContent": {"turnComplete": True}}])
