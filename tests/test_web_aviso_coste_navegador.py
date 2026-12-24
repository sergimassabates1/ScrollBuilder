"""El aviso de coste sobre el cuadro del chat, en un navegador a 1280, 390 y 375 px.

Playwright para Node; sin él, se salta. Datos ficticios."""

# ruff: noqa: RUF001  (el signo de multiplicar es el que se ve en pantalla)

from pathlib import Path
from typing import Any

import pytest
from navegador import (
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja import i18n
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


def test_el_aviso_dice_el_coste_sin_estorbar_para_enviar(tmp_path: Path) -> None:
    """Si la línea se corta, saca el menú de la pantalla o frena el envío, estorba; si no sale o la
    ✕ no se recuerda, no informa o molesta."""
    store = _conversaciones(tmp_path)
    runner = RunnerFalso(store)
    with servidor(tmp_path, store, runner) as url:
        v: dict[str, Any] = guion("aviso_coste_navegador.js", url, carpeta_capturas(tmp_path))
    assert v["errores"] == []
    for ancho in ("1280", "390", "375"):
        o = v[ancho]
        assert o["lineas"] == {
            "largo": "Opus ≈2× cuota · chat largo: relee 182 k tokens",
            "corto": "Fable gasta ≈4× la cuota de Sonnet",
            "sonnet": "Chat largo: cada respuesta relee 182 k tokens",
        }, ancho
        for medida in o["medidas"]:
            assert medida == {"alto": 24, "cortado": False, "scroll": False}, (ancho, medida)
        assert o["chips"] == {
            "opus": "Opus≈2×",
            "sonnet": "Sonnet",
            "haiku": "Haiku",
            "fable": "Fable≈4×",
        }
        assert o["menuDentro"], ancho
        assert o["porque"].startswith("Por token, estimado") and "chat nuevo" in o["porque"]
    assert len(runner.prompts) == 4  # con la línea puesta, enviar funciona (y el que esperó al PC)
    assert v["1280"]["foco"] and v["1280"]["sinConexion"]
    assert v["1280"]["trasCerrar"] == {"ya": False, "alRecargar": False, "otra": True}
    assert v["1280"]["alCambiarModelo"] == "Fable ≈4× cuota"
    assert v["1280"]["nueva"] == ["Opus gasta ≈2× la cuota de Sonnet", ""]


def test_en_ingles_las_tres_lineas_salen_traducidas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el traductor no reconoce una plantilla, la app en inglés enseña la línea en español."""
    monkeypatch.setattr(i18n, "_idioma", "en")
    store = _conversaciones(tmp_path)
    cfg = config(tmp_path)
    cfg.idioma = "en"
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        v = guion("aviso_coste_navegador.js", url, carpeta_capturas(tmp_path), extra=["en"])
    assert v["errores"] == []
    assert v["1280"]["lineas"] == {
        "largo": "Opus ≈2× quota · long chat: rereads 182k tokens",
        "corto": "Fable uses ≈4× Sonnet's quota",
        "sonnet": "Long chat: each reply rereads 182k tokens",
    }
