"""Una pregunta que no está en el Feed (pospuesta, o apartada de él) se contesta desde la ficha de su
tarea y la tarea sigue. Navegador real a 375 y 1280 px, en español e inglés; sin Playwright, se
salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import bandeja
from bandeja.config import Config
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_se_contesta_desde_la_ficha(tmp_path: Path, idioma: str) -> None:
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "idioma": idioma,
            "proyectos": {"web": {"repo": str(tmp_path), "name": "Online shop"}},
        }
    )
    ahora = datetime.now(UTC)
    manana = (ahora + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    pregunta = {
        "id": "q1",
        "to": "yo",
        "text": "Which payment method do we add first?",
        "options": ["A. Cards", "B. Bank transfer"],
        "recommendation": "A. Cards",
    }
    tarea = {
        "scope": "web",
        "owner": "web",
        "status": "blocked-question",
        "title": "Checkout payment method",
        "question": pregunta,
        "updatedAt": "2026-01-01T00:00:00Z",
    }
    for n in range(1, 5):  # las impares, pospuestas; las pares, apartadas del Feed
        extra = {"snoozeUntil": manana} if n % 2 else {}
        store.set("tasks", f"DEM-{n}", {**tarea, **extra}, None)
    for n in (2, 4):
        doc = store.get("tasks", f"DEM-{n}")
        assert doc
        clave = f"t:DEM-{n}@{tarea['updatedAt']}"
        bandeja.posponer_mazo(store, clave, hasta=ahora + timedelta(days=1), ahora=ahora)
    assert bandeja.items(store, None, ahora)["preguntas"] == []  # ninguna está en el Feed
    runner = RunnerFalso(store)
    with servidor(tmp_path, store, runner, cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "ficha_responder_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=180,
            extra=[idioma],
        )
    assert res["errores"] == []
    for r in res["casos"]:
        assert r["recomendada"] == 1 and r["cerrar"] == {"es": "Cerrar", "en": "Close"}[idioma]
        assert r["opciones"] == 4 and r["marcada"] and r["desborda"] is False, r
        assert r.get("escrito", "Both, cards first") == "Both, cards first"
    respuestas = {}
    for n in range(1, 5):
        doc = store.get("tasks", f"DEM-{n}")
        assert doc and doc["data"]["status"] == "running"
        assert "snoozeUntil" not in doc["data"]
        respuestas[n] = doc["data"]["question"]["answer"]
    assert respuestas == {
        1: "B. Bank transfer",
        2: "Both, cards first",
        3: "A. Cards",
        4: "Both, cards first",
    }
    assert len(runner.prompts) == 4  # cada tarea sigue
