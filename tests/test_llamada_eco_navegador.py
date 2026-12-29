"""La llamada en el móvil sin cascos (SB-695), de punta a punta en un navegador.

La IA no se corta con su propio altavoz, con cascos se queda el micro abierto, y una consulta lenta
no deja la voz muda."""

import asyncio
import base64
import json
import math
import struct
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

import bandeja.app
from bandeja import llamada_ext, mazo_ext
from bandeja.extensiones import Registro
from bandeja.llamada import falso
from bandeja.store import Store

pytestmark = requiere_playwright

VOZ_S = 3  # lo que habla la IA
TONO = base64.b64encode(
    b"".join(
        struct.pack("<h", int(6000 * math.sin(i * 2 * math.pi * 300 / 24000)))
        for i in range(24000 * VOZ_S)
    )
).decode()


def _sonoro(mensaje: dict[str, Any]) -> bool:
    return any(base64.b64decode(mensaje["realtimeInput"]["audio"]["data"]))


@pytest.mark.parametrize(("nivel", "eco"), [(0.25, True), (0.01, False)])
def test_la_ia_no_se_corta_con_su_altavoz(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, nivel: float, eco: bool
) -> None:
    visto: dict[str, Any] = {"voz": [], "respuesta": "", "tarde": "", "espera": 0.0}

    async def live_falso(ws: WebSocket) -> None:
        await ws.accept()
        assert falso.canjear_ticket(ws.query_params.get("ticket") or "") is not None
        habla_hasta = 0.0
        pidio = 0.0

        async def enviar(m: dict[str, Any]) -> None:
            await ws.send_text(json.dumps(m))

        async def guion_de_voz() -> None:
            nonlocal habla_hasta, pidio
            await asyncio.sleep(0.3)
            habla_hasta = time.monotonic() + VOZ_S
            audio = {"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": TONO}}
            await enviar({"serverContent": {"modelTurn": {"parts": [audio]}}})
            await asyncio.sleep(VOZ_S)
            await enviar({"serverContent": {"turnComplete": True}})
            pidio = time.monotonic()
            llamada_ = {"id": "c1", "name": "consultar", "args": {"que": "mazo"}}
            await enviar({"toolCall": {"functionCalls": [llamada_]}})

        tarea = None
        try:
            await ws.receive_text()
            await enviar({"setupComplete": {}})
            tarea = asyncio.ensure_future(guion_de_voz())
            while True:
                m = json.loads(await ws.receive_text())
                rt = m.get("realtimeInput") or {}
                if "audio" in rt and time.monotonic() < habla_hasta:
                    visto["voz"].append(_sonoro(m))
                if "text" in rt:
                    visto["tarde"] = rt["text"]
                    visto["tarde_tras"] = time.monotonic() - habla_hasta
                if "toolResponse" in m:
                    r = m["toolResponse"]["functionResponses"][0]
                    visto["respuesta"] = r["response"]["result"]
                    visto["espera"] = time.monotonic() - pidio
                    # La voz dice que lo está mirando mientras la consulta acaba.
                    habla_hasta = time.monotonic() + VOZ_S
                    audio = {"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": TONO}}
                    await enviar({"serverContent": {"modelTurn": {"parts": [audio]}}})
                    await enviar({"serverContent": {"turnComplete": True}})
        except WebSocketDisconnect:
            pass
        finally:
            if tarea:
                tarea.cancel()

    crear = bandeja.app.crear_app

    def con_voz_de_prueba(*args: Any, **kwargs: Any) -> Any:
        app = crear(*args, **kwargs)
        app.router.routes.insert(0, WebSocketRoute("/api/llamada/live/falso", live_falso))
        return app

    monkeypatch.setattr("navegador.crear_app", con_voz_de_prueba)
    cfg = config(tmp_path)
    registro = Registro([mazo_ext.extension(cfg), llamada_ext.extension(cfg)])
    store = Store(tmp_path / "t.db")
    llamada = "llamada-de-prueba"
    inicio = {"inicio": datetime.now(UTC).isoformat(), "motor": falso.MODELO}
    store.set("llamadas", llamada, inicio, None)
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion(
            "llamada_eco_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[falso.emitir_ticket({}), llamada, str(nivel)],
        )
    assert res["errores"] == []
    eventos = store.get("llamadas", llamada)["data"]["eventos"]  # type: ignore[index]
    cortes = [e for e in eventos if e["tipo"] == "corte_voz"]
    modos = [e["texto"] for e in eventos if e["tipo"] == "audio_modo"]
    if eco:  # por el altavoz: nada de su voz vuelve al modelo y no se corta
        assert cortes == []
        assert modos[-1].startswith("medio")
        # El primer trozo puede llegar antes de que la IA empiece a sonar en el navegador.
        assert sum(visto["voz"]) <= len(visto["voz"]) // 10, visto["voz"]
    else:  # con cascos: el micro acaba abierto sin pulsar nada
        assert modos[-1].startswith("dúplex")
    # La consulta tarda 8 s: la voz tiene respuesta antes y lo leído le llega después.
    assert "Está tardando" in visto["respuesta"]
    assert visto["espera"] < 7.5
    assert "Ha llegado lo que estabas mirando" in visto["tarde"]
    assert visto["tarde_tras"] > 0  # después de callar, no encima
