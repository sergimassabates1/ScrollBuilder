"""La llamada con Qwen Omni Realtime: mensajes, setup, tickets, puente y coste."""

from __future__ import annotations

import asyncio
import json

import pytest

from bandeja.llamada import qwen as llamada_qwen
from bandeja.llamada.qwen import Traductor

CFG = {
    "systemInstruction": {"parts": [{"text": "Eres la voz."}]},
    "tools": [
        {
            "functionDeclarations": [
                {
                    "name": "encargar",
                    "description": "Encarga.",
                    "behavior": "NON_BLOCKING",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {"proyecto": {"type": "STRING", "enum": ["a", "b"]}},
                        "required": ["proyecto"],
                    },
                }
            ]
        },
        {"googleSearch": {}},
    ],
}


def test_session_update_traduce_instrucciones_y_herramientas():
    s = llamada_qwen.session_update(CFG)["session"]
    assert s["instructions"].startswith("Eres la voz.")
    assert "no tienes búsqueda" in s["instructions"]
    assert s["voice"] == "Bodega"
    assert s["turn_detection"]["silence_duration_ms"] == 1200
    (herramienta,) = s["tools"]  # googleSearch no viaja: Qwen no la admite con herramientas
    f = herramienta["function"]
    assert f["name"] == "encargar"
    assert "behavior" not in f
    assert f["parameters"]["type"] == "object"
    assert f["parameters"]["properties"]["proyecto"] == {"type": "string", "enum": ["a", "b"]}
    assert "enable_search" not in s


def test_audio_del_navegador_a_qwen():
    t = Traductor(CFG)
    m = {"realtimeInput": {"audio": {"data": "AAAA", "mimeType": "audio/pcm;rate=16000"}}}
    assert t.a_qwen(m) == [{"type": "input_audio_buffer.append", "audio": "AAAA"}]


def test_respuesta_de_herramienta_a_function_call_output():
    t = Traductor(CFG)
    m = {
        "toolResponse": {
            "functionResponses": [
                {"id": "call_1", "name": "encargar", "response": {"result": "Encargado: X (T-1)"}}
            ]
        }
    }
    out = t.a_qwen(m)
    assert out[0] == {
        "type": "conversation.item.create",
        "item": {
            "type": "function_call_output",
            "call_id": "call_1",
            "output": "Encargado: X (T-1)",
        },
    }
    assert out[1] == {"type": "response.create"}


def test_setup_complete_una_sola_vez():
    t = Traductor(CFG)
    assert t.de_qwen({"type": "session.updated"}) == [{"setupComplete": {}}]
    assert t.de_qwen({"type": "session.updated"}) == []


def test_audio_y_transcripciones_de_qwen_a_navegador():
    t = Traductor(CFG)
    (a,) = t.de_qwen({"type": "response.audio.delta", "delta": "QUJD"})
    assert a["serverContent"]["modelTurn"]["parts"][0]["inlineData"]["data"] == "QUJD"
    assert t.de_qwen({"type": "response.audio_transcript.delta", "delta": "Hola"}) == [
        {"serverContent": {"outputTranscription": {"text": "Hola"}}}
    ]
    ev = {"type": "conversation.item.input_audio_transcription.completed", "transcript": "Dime"}
    assert t.de_qwen(ev) == [{"serverContent": {"inputTranscription": {"text": "Dime"}}}]
    assert t.de_qwen({**ev, "transcript": "  "}) == []


def test_interrupcion_solo_si_la_ia_estaba_hablando():
    t = Traductor(CFG)
    assert t.de_qwen({"type": "input_audio_buffer.speech_started"}) == []
    t.de_qwen({"type": "response.audio.delta", "delta": "QQ=="})
    assert t.de_qwen({"type": "input_audio_buffer.speech_started"}) == [
        {"serverContent": {"interrupted": True}}
    ]
    assert t.de_qwen({"type": "input_audio_buffer.speech_stopped"}) == [
        {"voiceActivity": {"voiceActivityType": "ACTIVITY_END"}}
    ]


def test_llamada_a_herramienta():
    t = Traductor(CFG)
    ev = {
        "type": "response.function_call_arguments.done",
        "name": "encargar",
        "call_id": "call_9",
        "arguments": ' {"proyecto": "a"}',
    }
    assert t.de_qwen(ev) == [
        {
            "toolCall": {
                "functionCalls": [{"id": "call_9", "name": "encargar", "args": {"proyecto": "a"}}]
            }
        }
    ]
    malo = t.de_qwen({**ev, "arguments": "{no json"})
    assert malo[0]["toolCall"]["functionCalls"][0]["args"] == {}


def test_response_done_manda_uso_y_cierra_turno():
    t = Traductor(CFG)
    ev = {
        "type": "response.done",
        "response": {
            "usage": {
                "input_tokens": 524,
                "output_tokens": 43,
                "input_tokens_details": {"text_tokens": 487, "audio_tokens": 37},
                "output_tokens_details": {"text_tokens": 10, "audio_tokens": 33},
            }
        },
    }
    uso, fin = t.de_qwen(ev)
    assert uso["usageMetadata"]["promptTokensDetails"] == [
        {"modality": "AUDIO", "tokenCount": 37},
        {"modality": "TEXT", "tokenCount": 487},
    ]
    assert uso["usageMetadata"]["responseTokensDetails"][0] == {
        "modality": "AUDIO",
        "tokenCount": 33,
    }
    assert fin == {"serverContent": {"turnComplete": True}}
    assert t.de_qwen({"type": "response.done", "response": {}}) == [fin]


def test_tickets_un_solo_uso_y_caducan():
    ahora = [100.0]
    ticket = llamada_qwen.emitir_ticket(CFG, reloj=lambda: ahora[0])
    assert llamada_qwen.canjear_ticket(ticket, reloj=lambda: ahora[0]) is CFG
    assert llamada_qwen.canjear_ticket(ticket, reloj=lambda: ahora[0]) is None
    ticket = llamada_qwen.emitir_ticket(CFG, reloj=lambda: ahora[0])
    ahora[0] += llamada_qwen.TICKET_S + 1
    assert llamada_qwen.canjear_ticket(ticket, reloj=lambda: ahora[0]) is None
    assert llamada_qwen.canjear_ticket("no existe") is None


def test_los_precios_de_qwen_no_facturan_el_texto_de_salida():
    flash = llamada_qwen.precios("qwen3.5-omni-flash-realtime")
    assert flash["salida_audio"] == 17.7 and flash["salida_texto"] == 0.0
    assert llamada_qwen.precios("otro-modelo") == flash  # un modelo desconocido usa el de serie


@pytest.mark.parametrize("prefijo", ["BANDEJA_QWEN_", "SB_QWEN_"])
def test_el_modelo_y_la_url_se_cambian_por_entorno_con_el_nombre_viejo_aceptado(
    monkeypatch, prefijo
):
    for n in ("BANDEJA_QWEN_", "SB_QWEN_"):
        monkeypatch.delenv(n + "MODELO", raising=False)
        monkeypatch.delenv(n + "WS", raising=False)
    assert llamada_qwen.modelo() == llamada_qwen.MODELO
    assert llamada_qwen.url().startswith(llamada_qwen.URL_BASE)
    monkeypatch.setenv(prefijo + "MODELO", "qwen3.5-omni-plus-realtime")
    monkeypatch.setenv(prefijo + "WS", "ws://127.0.0.1:9/realtime")
    assert llamada_qwen.modelo() == "qwen3.5-omni-plus-realtime"
    assert llamada_qwen.url() == "ws://127.0.0.1:9/realtime?model=qwen3.5-omni-plus-realtime"


def test_el_nombre_nuevo_manda_sobre_el_viejo(monkeypatch):
    monkeypatch.setenv("SB_QWEN_MODELO", "qwen3.5-omni-flash-realtime")
    monkeypatch.setenv("BANDEJA_QWEN_MODELO", "qwen3.5-omni-plus-realtime")
    assert llamada_qwen.modelo() == "qwen3.5-omni-plus-realtime"
    monkeypatch.setenv(
        "BANDEJA_QWEN_MODELO", "no-existe"
    )  # uno que no está en la lista: el de serie
    assert llamada_qwen.modelo() == llamada_qwen.MODELO


# --- el puente con un DashScope falso ----------


class RemotoFalso:
    def __init__(self, guion, rechaza=None):
        self.guion = guion  # eventos que «manda Qwen» tras el session.update
        self.rechaza = rechaza  # un error en vez de `session.updated`: el setup se rechaza
        self.recibidos: list[dict] = []
        self._cola: asyncio.Queue = asyncio.Queue()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def send(self, crudo):
        ev = json.loads(crudo)
        self.recibidos.append(ev)
        if ev["type"] == "session.update":
            if self.rechaza:
                await self._cola.put(json.dumps(self.rechaza))
                await self._cola.put(None)
                return
            await self._cola.put(json.dumps({"type": "session.updated"}))
            for g in self.guion:
                await self._cola.put(json.dumps(g))
            await self._cola.put(None)

    def __aiter__(self):
        return self

    async def __anext__(self):
        x = await self._cola.get()
        if x is None:
            raise StopAsyncIteration
        return x


class NavegadorFalso:
    def __init__(self, mensajes):
        self.entrada: asyncio.Queue = asyncio.Queue()
        for m in mensajes:
            self.entrada.put_nowait({"type": "websocket.receive", "text": json.dumps(m)})
        self.enviados: list[dict] = []
        self.cierre = None

    async def receive(self):
        return await self.entrada.get()

    async def send_text(self, texto):
        self.enviados.append(json.loads(texto))

    async def close(self, code=1000, reason=""):
        self.cierre = (code, reason)


def test_puente_de_punta_a_punta():
    remoto = RemotoFalso(
        [
            {"type": "response.audio.delta", "delta": "QUJD"},
            {"type": "response.done", "response": {"usage": {"input_tokens": 5}}},
        ]
    )
    visto = {}

    def conectar(url, cabeceras):
        visto.update(url=url, cabeceras=cabeceras)
        return remoto

    nav = NavegadorFalso([{"setup": {"model": "x"}}])
    asyncio.run(llamada_qwen.puente(nav, CFG, "sk-secreta", conectar=conectar))
    assert visto["cabeceras"] == {"Authorization": "Bearer sk-secreta"}
    assert "model=qwen3.5-omni-flash-realtime" in visto["url"]
    assert remoto.recibidos[0]["type"] == "session.update"
    assert nav.enviados[0] == {"setupComplete": {}}
    assert "inlineData" in json.dumps(nav.enviados[1])
    assert nav.enviados[-1] == {"serverContent": {"turnComplete": True}}
    assert nav.cierre == (1000, "")


def test_puente_setup_rechazado_cierra_sin_filtrar_la_clave():
    error = {"type": "error", "error": {"message": "mala clave sk-secreta"}}
    remoto = RemotoFalso([], rechaza=error)
    nav = NavegadorFalso([])
    asyncio.run(llamada_qwen.puente(nav, CFG, "sk-secreta", conectar=lambda u, c: remoto))
    assert nav.cierre[0] == 1011
    assert "sk-secreta" not in nav.cierre[1]


def test_puente_un_error_en_mitad_de_la_llamada_no_la_corta():
    remoto = RemotoFalso(
        [
            {"type": "error", "error": {"message": "ya hay una respuesta en curso"}},
            {"type": "response.audio.delta", "delta": "QUJD"},
        ]
    )
    nav = NavegadorFalso([])
    asyncio.run(llamada_qwen.puente(nav, CFG, "sk-secreta", conectar=lambda u, c: remoto))
    assert nav.cierre == (1000, "")
    assert any("inlineData" in json.dumps(m) for m in nav.enviados)
