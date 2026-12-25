"""El coste de cada modelo en el selector del chat, en un navegador a 1280, 390 y 375 px.

Playwright para Node; sin él, se salta. Datos ficticios."""

# ruff: noqa: RUF001  (el signo de multiplicar es el que se ve en pantalla)

from pathlib import Path
from typing import Any

from navegador import (
    RunnerFalso,
    carpeta_capturas,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja.store import Store

pytestmark = requiere_playwright


def _conversaciones(tmp_path: Path) -> Store:
    store = Store(tmp_path / "t.db")
    turnos = [
        ("Revisa por qué el dictado tarda en el móvil", "Lo he medido: el audio tarda 1,8 s."),
        ("Arréglalo", "Hecho. Ahora el audio se envía por trozos y el texto aparece al hablar."),
        ("Bien. ¿Qué queda?", "Quedan dos cosas: el README en inglés y los datos de prueba."),
    ]
    for sid, modelo, tokens, titulo in (
        ("largo", "opus", 182_000, "Dictado lento en el móvil"),
        ("corto", "fable", 20_000, "Nombre del repo"),
        ("sonnet", "sonnet", 182_000, "Charla larga"),
    ):
        sesion = {
            "scope": "demo",
            "title": titulo,
            "owner": "ana",
            "model": modelo,
            "started": True,
            "contexto": {"tokens": tokens, "ventana": 1_000_000},
        }
        store.set("sessions", sid, sesion, None)
        for i, (pide, contesta) in enumerate(turnos):
            run = {
                "session": sid,
                "status": "done",
                "prompt": pide,
                "steps": [{"type": "text", "text": contesta}],
                "createdAt": f"2026-01-01T10:0{i}:00.000Z",
            }
            store.set("runs", f"{sid}-{i}", run, None)
    return store


def test_el_coste_sale_en_el_selector_y_no_sobre_el_cuadro(tmp_path: Path) -> None:
    """El coste se consulta al elegir modelo; con Opus, Fable o un chat largo no sale nada más."""
    store = _conversaciones(tmp_path)
    runner = RunnerFalso(store)
    with servidor(tmp_path, store, runner) as url:
        v: dict[str, Any] = guion("aviso_coste_navegador.js", url, carpeta_capturas(tmp_path))
    assert v["errores"] == []
    for ancho in ("1280", "390", "375"):
        o = v[ancho]
        assert o["sobreElCuadro"] == {"largo": False, "corto": False, "sonnet": False}, ancho
        assert o["chips"] == {
            "opus": "Opus≈2×",
            "sonnet": "Sonnet",
            "haiku": "Haiku",
            "fable": "Fable≈4×",
        }
        assert o["menuDentro"], ancho
    assert len(runner.prompts) == 3
