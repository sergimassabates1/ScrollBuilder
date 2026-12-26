"""Con la app en inglés, la llamada no enseña español: el botón del Feed, su selector, el aviso sin
clave, la llamada flotante y a pantalla completa, sus tarjetas en Integraciones y el registro.

La voz es la de prueba (sin clave ni nube). Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se
salta."""

import re
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket

import bandeja.app
from bandeja import i18n, integraciones_ext, llamada_ext, mazo_ext, reunion_ext
from bandeja.extensiones import Registro
from bandeja.llamada import falso
from bandeja.store import Store

pytestmark = requiere_playwright

ESPANOL = re.compile(
    r"[áéíóúñ¿¡«»]|\b(de|del|el|la|los|las|que|para|con|sin|por|llamar|llamada|llamadas|voz|"
    r"hablar|colgar|escuchando|silenciar|cascos|transcripción|ajustes|encargo|mejoras)\b",
    re.IGNORECASE,
)

# El código de una tarea no es texto («VOZ-1»).
CODIGO = re.compile(r"\b[A-Z]{2,}-\d+\b")
# Lo justo del setup para que la voz de prueba encargue en el proyecto que hay.
ENCARGAR = {"name": "encargar", "parameters": {"properties": {"proyecto": {"enum": ["demo"]}}}}
SETUP = {"tools": [{"functionDeclarations": [ENCARGAR]}]}


def _montar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pasos: list[dict[str, Any]] | None = None
) -> tuple[Any, Registro]:
    """La app en inglés con la voz de prueba colgada de `/api/llamada/live/falso`."""

    async def live_falso(ws: WebSocket) -> None:
        await ws.accept()
        setup = falso.canjear_ticket(ws.query_params.get("ticket") or "")
        motor = falso.MotorFalso({"pausa_s": 0.1, "guion": pasos})
        assert setup is not None and motor.puente is not None
        await motor.puente(ws, setup, "")

    crear = bandeja.app.crear_app

    def con_voz_de_prueba(*args: Any, **kwargs: Any) -> Any:
        app = crear(*args, **kwargs)
        app.router.routes.insert(0, WebSocketRoute("/api/llamada/live/falso", live_falso))
        return app

    monkeypatch.setattr("navegador.crear_app", con_voz_de_prueba)
    cfg = config(tmp_path).model_copy(update={"idioma": "en"})
    registro = Registro(
        [
            mazo_ext.extension(cfg),
            llamada_ext.extension(cfg),
            reunion_ext.extension(cfg),
            integraciones_ext.extension(cfg),
        ]
    )
    return cfg, registro


def test_la_llamada_en_ingles_no_ensena_espanol(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, registro = _montar(tmp_path, monkeypatch)
    store = Store(tmp_path / "t.db")
    try:
        with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
            res = guion(
                "llamada_ingles_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=150,
                extra=[falso.emitir_ticket(SETUP)],
            )
    finally:
        i18n.fijar("es")
    assert res["errores"] == []
    assert "Integrations" in res["pantallas"]["aviso-sin-clave"]
    assert "Call" in res["pantallas"]["feed"]
    espanol = {
        nombre: sorted({x for x in texto.splitlines() if ESPANOL.search(CODIGO.sub("", x))})
        for nombre, texto in res["pantallas"].items()
    }
    assert {n: v for n, v in espanol.items() if v} == {}


def _pregunta(store: Store, tid: str, texto: str, opciones: list[str]) -> None:
    store.set(
        "tasks",
        tid,
        {
            "title": texto,
            "scope": "demo",
            "owner": "demo-cto",
            "status": "blocked-question",
            "kind": "task",
            "question": {"id": "q1", "to": "yo", "text": texto, "options": opciones},
            "timeline": [],
            "createdAt": "2026-12-01T09:00:00Z",
            "updatedAt": "2026-12-01T09:00:00Z",
        },
        None,
    )


def _dice(frase: str, accion: str, **args: Any) -> list[dict[str, Any]]:
    return [
        {"usuario": frase},
        {"herramienta": "mazo", "args": {"accion": accion, **args}},
        {"asistente": "Right."},
    ]


def test_la_voz_en_ingles_responde_y_descarta_tras_oir_yes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lo que la voz pinta sobre la carta sale en inglés y el «yes» dicho la contesta."""
    pasos = [
        *_dice("Hmm.", "elegir", opcion=1),  # audio dudoso: pregunta antes
        *_dice("Yes.", "confirmar"),
        *_dice("Dismiss it.", "descartar"),  # la carta tiene pregunta: pide «yes, dismiss it»
        *_dice("Yes, dismiss it.", "confirmar"),
    ]
    cfg, registro = _montar(tmp_path, monkeypatch, pasos)
    store = Store(tmp_path / "t.db")
    _pregunta(store, "T-1", "Which data set do we use?", ["A) First set", "B) Second set"])
    _pregunta(store, "T-2", "What about the pilot run?", ["A) Keep going", "B) Halt"])
    _pregunta(store, "T-3", "Which region goes first?", ["A) North", "B) South"])
    try:
        with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
            res = guion(
                "llamada_ingles_voz_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=150,
                extra=[falso.emitir_ticket({})],
            )
    finally:
        i18n.fijar("es")
    assert res["errores"] == []
    assert [a for a in res["avisos"] if ESPANOL.search(CODIGO.sub("", a))] == []
    preguntas = [store.get("tasks", t)["data"]["question"] for t in ("T-1", "T-2", "T-3")]  # type: ignore[index]
    respuestas = [q.get("answer") for q in preguntas]
    assert (
        len([r for r in respuestas if r]) == 1
    )  # una respondida, otra descartada y otra por contestar
