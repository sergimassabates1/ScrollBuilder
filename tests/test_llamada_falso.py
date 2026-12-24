"""El motor `falso` de la llamada: ticket, WebSocket local y guion en el formato de Gemini Live."""

import asyncio
import json
import subprocess
import sys
from datetime import UTC, datetime
from typing import Any

import pytest
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.testclient import TestClient
from starlette.websockets import WebSocket, WebSocketDisconnect

from bandeja import llamada_ext
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.llamada import falso
from bandeja.llamada.falso import MotorFalso
from bandeja.llamada.motor import CAPACIDAD

SETUP = {
    "model": "models/falso",
    "tools": [
        {
            "functionDeclarations": [
                {
                    "name": "encargar",
                    "description": "Encarga.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "proyecto": {"type": "STRING", "enum": ["proy-a", "proy-b"]}
                        },
                    },
                }
            ]
        }
    ],
}
AHORA = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _rapido(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(falso, "SETUP_ESPERA_S", 0.05)
    monkeypatch.setattr(falso, "RESPUESTA_S", 0.5)
    monkeypatch.delenv(falso.ENV, raising=False)


def _app(motor: MotorFalso) -> Starlette:
    """La ruta de la bandeja en miniatura: canjea el ticket y abre el puente del motor."""

    async def live_falso(ws: WebSocket) -> None:
        await ws.accept()
        setup = falso.canjear_ticket(ws.query_params.get("ticket") or "")
        if setup is None:
            await ws.close(code=4401)
            return
        assert motor.puente is not None
        await motor.puente(ws, setup, "")

    return Starlette(routes=[WebSocketRoute("/api/llamada/live/falso", live_falso)])


def test_es_un_motor_de_llamada_sin_clave_ni_coste() -> None:
    motor = MotorFalso()
    assert motor.puente is not None
    assert (motor.id, motor.modelo) == ("falso", "falso-live")
    assert motor.coste_usd({"entrada_audio": 10**6, "salida_audio": 10**6}) == 0.0
    assert set(motor.precios()) == {
        "entrada_audio",
        "entrada_texto",
        "salida_audio",
        "salida_texto",
    }


def test_emitir_da_un_ticket_de_un_solo_uso_que_trae_el_setup() -> None:
    r = MotorFalso().emitir("", SETUP, AHORA)
    assert r["modelo"] == "falso-live" and r["ws"] == "/api/llamada/live/falso"
    assert r["expira"] == "2026-01-01T10:01:00Z"
    assert falso.canjear_ticket(r["token"]) == SETUP
    assert falso.canjear_ticket(r["token"]) is None  # ya usado
    assert falso.canjear_ticket("no existe") is None


def _respuesta(id: str, nombre: str) -> str:
    return json.dumps(
        {
            "toolResponse": {
                "functionResponses": [{"id": id, "name": nombre, "response": {"result": "ok"}}]
            }
        }
    )


def test_el_websocket_habla_en_formato_gemini_con_un_toolcall_de_encargar() -> None:
    motor = MotorFalso()
    ticket = motor.emitir("", SETUP, AHORA)["token"]
    recibidos: list[dict[str, Any]] = []
    with TestClient(_app(motor)).websocket_connect(
        f"/api/llamada/live/falso?ticket={ticket}"
    ) as ws:
        ws.send_text(json.dumps({"setup": {}}))
        while True:
            m = json.loads(ws.receive_text())
            recibidos.append(m)
            if "toolCall" in m:
                (fc,) = m["toolCall"]["functionCalls"]
                assert fc["name"] == "encargar"
                assert fc["args"] == {"proyecto": "proy-a", "encargo": "Revisar la landing"}
                ws.send_text(_respuesta(fc["id"], "encargar"))
            elif m == {"serverContent": {"turnComplete": True}} and any(
                "toolCall" in r for r in recibidos
            ):
                break
    assert recibidos[0] == {"setupComplete": {}}
    texto = json.dumps(recibidos, ensure_ascii=False)
    assert "outputTranscription" in texto and "inputTranscription" in texto
    assert "inlineData" in texto and "usageMetadata" in texto
    assert "Encarga revisar la landing" in texto
    assert any("toolResponse" in m for m in motor.recibidos)  # el puente oyó la respuesta


def test_un_guion_propio_y_el_ticket_solo_vale_una_vez() -> None:
    motor = MotorFalso({"guion": [{"usuario": "hola"}, {"asistente": "buenas"}]})
    ticket = motor.emitir("", SETUP, AHORA)["token"]
    cliente = TestClient(_app(motor))
    with cliente.websocket_connect(f"/api/llamada/live/falso?ticket={ticket}") as ws:
        ws.send_text("{}")
        vistos = [json.loads(ws.receive_text()) for _ in range(7)]
    assert vistos[0] == {"setupComplete": {}}
    assert vistos[1] == {"serverContent": {"inputTranscription": {"text": "hola"}}}
    assert vistos[-1] == {"serverContent": {"turnComplete": True}}
    with (
        pytest.raises(WebSocketDisconnect) as caido,
        cliente.websocket_connect(f"/api/llamada/live/falso?ticket={ticket}") as ws,
    ):
        ws.receive_text()  # sin ticket vivo, la ruta cierra con 4401
    assert caido.value.code == 4401


def test_el_puente_sigue_si_el_navegador_no_contesta_la_herramienta() -> None:
    class Nav:
        def __init__(self) -> None:
            self.enviados: list[dict[str, Any]] = []
            self.cierre: int | None = None
            self.cola: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

        async def receive(self) -> dict[str, Any]:
            return await self.cola.get()

        async def send_text(self, texto: str) -> None:
            self.enviados.append(json.loads(texto))
            if len(self.enviados) >= 6:  # tras el último paso, la persona cuelga
                self.cola.put_nowait({"type": "websocket.disconnect"})

        async def close(self, code: int = 1000, reason: str = "") -> None:
            self.cierre = code

    nav = Nav()
    guion = [{"herramienta": "cambiar_vista", "args": {"vista": "chat"}}, {"asistente": "ok"}]
    asyncio.run(MotorFalso({"guion": guion}).puente(nav, SETUP, ""))
    assert nav.enviados[1]["toolCall"]["functionCalls"][0]["name"] == "cambiar_vista"
    assert nav.enviados[-1] == {"serverContent": {"turnComplete": True}}
    assert nav.cierre == 1000


# --- cuándo existe el proveedor ---------------------------------------------------------------


def test_sin_pedirlo_no_hay_proveedor_falso() -> None:
    assert falso.habilitado(Config()) is False
    ids = [p.id for p in Registro([llamada_ext.extension(Config())]).proveedores(CAPACIDAD)]
    assert ids == ["gemini", "qwen", "openrouter"]  # los reales; el falso no sale sin pedirlo


def test_con_el_entorno_o_la_config_aparece(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(falso.ENV, "1")
    assert falso.habilitado(Config()) is True
    monkeypatch.delenv(falso.ENV)
    cfg = Config.model_validate({"ext": {"llamada": {"falsos": True}}})
    assert falso.habilitado(cfg) is True
    for valor in (False, "true", 1, None):  # solo `true` de verdad
        malo = Config.model_validate({"ext": {"llamada": {"falsos": valor}}})
        assert falso.habilitado(malo) is False
    monkeypatch.setenv(falso.ENV, "0")
    assert falso.habilitado(Config()) is False


def test_el_proveedor_falso_no_pide_clave_ni_sale_en_la_tarjeta() -> None:
    cfg = Config.model_validate({"ext": {"llamada": {"falsos": True}}})
    reg = Registro([llamada_ext.extension(cfg)])
    p = reg.proveedor("llamada", "falso")
    assert [x.id for x in reg.proveedores(CAPACIDAD)] == ["gemini", "qwen", "openrouter", "falso"]
    assert p is not None
    assert (p.id, p.capacidad) == ("falso", "llamada")
    assert p.necesita_clave is False and p.en_tarjeta is False and p.disponible()
    assert isinstance(p.crear({}), MotorFalso)
    assert reg.proveedor("llamada", "falso") is p
    assert reg.proveedores("voz") == []  # no es de la capacidad de dictado


def test_el_motor_falso_recibe_su_guion_por_la_configuracion_del_proveedor() -> None:
    motor = falso.proveedor().crear({"guion": [{"asistente": "x"}]})
    assert motor.guion == [{"asistente": "x"}]


def test_nada_del_paquete_de_la_llamada_importa_sb() -> None:
    """`bandeja.llamada` (con sus tareas, encargos y eventos) y
    `bandeja.llamada_ext` se cargan sin `sb`."""
    codigo = (
        "import sys, bandeja.llamada, bandeja.llamada.ganchos, bandeja.llamada.motor, "
        "bandeja.llamada.falso, bandeja.llamada.qwen, bandeja.llamada.tickets, "
        "bandeja.llamada.tareas, bandeja.llamada.encargo, bandeja.llamada.eventos, "
        "bandeja.llamada_ext, bandeja.extensiones; "
        "malos = [m for m in sys.modules if m == 'sb' or m.startswith('sb.')]; "
        "assert not malos, malos"
    )
    r = subprocess.run([sys.executable, "-I", "-c", codigo], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
