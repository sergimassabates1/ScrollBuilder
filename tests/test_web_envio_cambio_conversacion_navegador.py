"""Enviar y cambiar de conversación antes de que acabe el envío, en un navegador real.

El caso real: se dicta en una conversación, se da a Enviar (que espera a que acabe la transcripción) y,
mientras tanto, se abre otra. El mensaje es de la conversación de origen: solo debe salir ahí.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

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


def test_el_mensaje_solo_sale_en_la_conversacion_de_origen(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    for sid, titulo in (("sa", "Conversación A"), ("sb", "Conversación B")):
        store.set(
            "sessions",
            sid,
            {"scope": "demo", "title": titulo, "task": None, "owner": "ana", "started": True},
            None,
        )
    runner = RunnerFalso(store)
    with servidor(tmp_path, store, runner) as url:
        res: dict[str, Any] = guion(
            "envio_cambio_conversacion_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    assert runner.prompts == ["mensaje de A"]  # un solo envío, a la de origen
    assert "mensaje de A" not in res["enB"]  # la B que se ve no lo recibe
    assert res["textareaB"] == ""
    assert res["enA"].count("mensaje de A") == 1  # al volver a la A, sale una vez
    assert res["errores"] == []
