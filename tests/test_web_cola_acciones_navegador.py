"""Las respuestas del usuario a una pregunta pasan por la cola de reintento, como el chat: si el PC se reinicia a
mitad de camino la respuesta sale una vez y no da «esa pregunta ya tiene respuesta» (409). Navegador real."""

from collections.abc import Iterator
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright

PREGUNTA = [
    {
        "question": "¿Qué color?",
        "header": "Color",
        "multiSelect": False,
        "options": [
            {"label": "Azul (Recomendada)", "description": "Confianza"},
            {"label": "Verde", "description": "Crecimiento"},
        ],
    }
]


@pytest.fixture(scope="module")
def corrida(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp_path = tmp_path_factory.mktemp("cola-acciones")
    store = Store(tmp_path / "t.db")
    store.set(
        "sessions",
        "sq",
        {"scope": "demo", "title": "Logo", "task": None, "owner": "ana", "started": True},
        None,
    )
    store.set(
        "runs",
        "rQ",
        {
            "session": "sq",
            "status": "done",
            "prompt": "elige",
            "createdAt": "2026-11-20T10:00:00Z",
            "endedAt": "2026-11-20T10:01:00Z",
            "steps": [
                {
                    "type": "tool",
                    "id": "q1",
                    "name": "mcp__bandeja__preguntar",
                    "pregunta": PREGUNTA,
                }
            ],
        },
        None,
    )
    doc = store.get("sessions", "sq")
    assert doc is not None
    store.update(
        "sessions",
        "sq",
        {"preguntaPendiente": {"run": "rQ", "tool": "q1", "at": "2026-11-20T10:01:00Z"}},
        doc["version"],
    )
    runner = RunnerFalso(store)
    with servidor(tmp_path, store, runner) as url:
        res = guion("cola_acciones_navegador.js", url, carpeta_capturas(tmp_path), timeout=120)
    yield {**res, "prompts": runner.prompts}


def test_la_respuesta_cuya_confirmacion_se_pierde_se_reintenta_con_su_cid_y_sale_una_vez(
    corrida: dict[str, Any],
) -> None:
    assert corrida["errores"] == []
    assert corrida["perdidasA"] == 1
    assert len(corrida["cidsA"]) == 2 and corrida["cidsA"][0] == corrida["cidsA"][1]  # mismo cid
    assert corrida["cidsA"][0]  # lleva cid: sin él el reintento daba 409
    assert len(corrida["prompts"]) == 1  # el PC la aplicó una sola vez
    assert corrida["guardadosA"] == 0  # confirmado: nada queda guardado en el móvil
