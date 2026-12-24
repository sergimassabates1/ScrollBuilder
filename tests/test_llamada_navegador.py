"""La llamada en directo del paquete, de punta a punta en un navegador.

Micro falso de Chromium y la voz `falso` (sin clave ni nube): conecta, muestra la transcripción y
un `encargar` de la voz deja la tarea en el tablero. Playwright para Node (`PLAYWRIGHT_NODE`);
sin él, se salta."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket

import bandeja.app
from bandeja import llamada_ext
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
]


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
    registro = Registro([llamada_ext.extension(cfg)])
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion(
            "llamada_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[falso.emitir_ticket({})],
        )
    assert res["errores"] == []
    assert res["transcripcion"][0] == "Ana: Encarga revisar la portada."
    assert any("Hecho, lo encargo." in linea for linea in res["transcripcion"])
    assert "Revisar la portada" in res["encargo"]
    assert any("llamada-live.js?v=" in s for s in res["scripts"])
    tareas = [t["data"] for t in store.query("tasks", [])]
    assert [t for t in tareas if "Revisar la portada" in str(t.get("title"))], tareas
