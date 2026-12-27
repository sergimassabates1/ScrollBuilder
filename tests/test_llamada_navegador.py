"""La llamada en directo del paquete, de punta a punta en un navegador.

Micro falso de Chromium y la voz `falso` (sin clave ni nube): el botón «Llamar» del Feed con su
selector, conecta, muestra la transcripción, un `encargar` de la voz deja la tarea en el tablero y
la llamada queda en el registro («Reuniones» y «Afinar las llamadas»). Playwright para Node (`PLAYWRIGHT_NODE`);
sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket

import bandeja.app
from bandeja import llamada_ext, mazo_ext, mazo_voz, reunion_ext
from bandeja.extensiones import Registro
from bandeja.llamada import falso
from bandeja.store import Store

pytestmark = requiere_playwright

GUION: list[dict[str, Any]] = [
    {"usuario": "Encarga revisar la portada."},
    {"asistente": "Hecho, lo encargo."},
    {
        "herramienta": "encargar",
        "args": {"proyecto": "demo", "encargo": "Revisar la portada de la web"},
    },
    {"pausa": 1},
    # Cartas por voz: elegir una opción y descartar la otra pregunta tras un «sí».
    {"usuario": "Elige la segunda opción."},
    {"herramienta": "mazo", "args": {"accion": "elegir", "opcion": 2}},
    {"asistente": "Elijo Azul."},
    {"pausa": 1},
    {"usuario": "Descarta la que queda."},
    {"herramienta": "mazo", "args": {"accion": "descartar"}},
    {"asistente": "¿La descarto?"},
    {"pausa": 1},
    {"usuario": "Sí, descártala."},
    {"herramienta": "mazo", "args": {"accion": "confirmar"}},
    {"asistente": "Listo."},
]

PREGUNTA = {
    "question": "¿Qué color?",
    "header": "Color",
    "multiSelect": False,
    "options": [{"label": "Verde"}, {"label": "Azul"}],
}


def sembrar_pregunta(store: Store, sid: str, titulo: str) -> None:
    """Una conversación que espera respuesta: su carta sale en el Feed."""
    at = "2026-01-01T09:00:00Z"
    store.set("sessions", sid, {"scope": "demo", "title": titulo, "createdAt": at}, None)
    paso = {"id": f"tool-{sid}", "pregunta": [PREGUNTA]}
    store.set("runs", f"run-{sid}", {"session": sid, "status": "done", "steps": [paso]}, None)
    pend = {"run": f"run-{sid}", "tool": f"tool-{sid}", "at": at}
    store.update(
        "sessions", sid, {"preguntaPendiente": pend}, store.get("sessions", sid)["version"]
    )


class RunnerQueContesta(RunnerFalso):
    """Como el de verdad: al llegar la respuesta, la conversación deja de esperarla."""

    async def start(
        self, session_id: str, prompt: str, *args: Any, responde_a: str | None = None, **kw: Any
    ) -> str:
        if responde_a:
            doc = self.store.get("sessions", session_id)
            assert doc is not None
            quitar = {"preguntaPendiente": {"__delete__": True}}
            self.store.update("sessions", session_id, quitar, doc["version"])
        return await super().start(session_id, prompt, *args, responde_a=responde_a, **kw)


def test_conecta_transcribe_y_deja_la_tarea(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    motor = falso.MotorFalso({"guion": GUION, "pausa_s": 0.1})

    async def live_falso(ws: WebSocket) -> None:
        await ws.accept()
        setup = falso.canjear_ticket(ws.query_params.get("ticket") or "")
        assert setup is not None and motor.puente is not None
        await motor.puente(ws, setup, "")

    crear = bandeja.app.crear_app

    def con_voz_de_prueba(*args: Any, **kwargs: Any) -> Any:
        app = crear(*args, **kwargs)
        app.router.routes.insert(0, WebSocketRoute("/api/llamada/live/falso", live_falso))
        return app

    monkeypatch.setattr("navegador.crear_app", con_voz_de_prueba)
    cfg = config(tmp_path)
    registro = Registro(
        [mazo_ext.extension(cfg), llamada_ext.extension(cfg), reunion_ext.extension(cfg)]
    )
    store = Store(tmp_path / "t.db")
    sembrar_pregunta(store, "sa", "Portada")
    sembrar_pregunta(store, "sb", "Carteles")
    llamada = "llamada-de-prueba"
    inicio = {"inicio": datetime.now(UTC).isoformat(), "motor": falso.MODELO}
    store.set("llamadas", llamada, inicio, None)
    with servidor(tmp_path, store, RunnerQueContesta(store), registro=registro, cfg=cfg) as url:
        res = guion(
            "llamada_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[falso.emitir_ticket({}), llamada],
        )
    assert res["errores"] == []
    assert res["transcripcion"][0] == "Ana: Encarga revisar la portada."
    assert any("Hecho, lo encargo." in linea for linea in res["transcripcion"])
    assert "Revisar la portada" in res["encargo"]
    assert any("llamada-live.js?v=" in s for s in res["scripts"])
    assert res["modelos"] == [
        "Gemini Live",
        "Qwen Omni",
        "OpenRouter",
    ]  # los de `proveedores("llamada")`
    assert "Revisar la portada" in res["registro"] or "Encarga revisar" in res["registro"]
    assert "Afinar las llamadas" in res["afinar"]
    assert "Probar el decisor" not in res["afinar"]  # ese enlace lo pone quien lo tiene
    tareas = [t["data"] for t in store.query("tasks", [])]
    assert [t for t in tareas if "Revisar la portada" in str(t.get("title"))], tareas
    # El encargo tiene su conversación.
    charlas = [d["data"] for d in store.query("sessions", [])]
    assert [c for c in charlas if "Revisar la portada" in str(c.get("title"))], charlas
    # Las dos preguntas salen del Feed: una contestada con «Azul» y la otra descartada.
    assert [c for c in mazo_voz.cartas(store) if c.tarjeta.pregunta] == []
    dichos = " ".join(str(d["data"].get("prompt")) for d in store.query("runs", []))
    assert "Azul" in dichos
    # Colgada y en el registro, sin audio (apagado de serie).
    (doc,) = store.query("llamadas", [])
    assert doc["data"]["fin"]
    assert res["audios"] and not any(a["guardado"] for a in res["audios"])
    assert not list(tmp_path.rglob("*.webm"))
