"""Pulsar «Chat» abre la lista de conversaciones, no la última abierta, en un navegador real.

El bucle que contó el usuario: abre una conversación, va a la Bandeja, vuelve a Chat y cargaba la
última, así
que nunca llegaba al historial. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def test_chat_abre_la_lista_y_no_la_ultima_conversacion(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    for sid, titulo in (("sa", "Conversación A"), ("sb", "Conversación B")):
        store.set(
            "sessions",
            sid,
            {"scope": "demo", "title": titulo, "task": None, "owner": "ana", "started": True},
            None,
        )
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res: dict[str, Any] = guion(
            "chat_lista_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    assert res["listaAlEntrar"]
    assert res["abierta"]
    assert res["listaTrasVolver"]  # el bucle: Bandeja → Chat deja la lista
    assert res["sbSesionTrasVolver"] is None  # y ya no recuerda la conversación
    assert res["filaMarcada"] == 0
    assert res["listaDesdeDentro"]  # pulsar Chat dentro de una conversación también
    assert res["recargaReabre"]  # recargar dentro de una conversación la reabre
    assert res["listaPorVoz"]  # «ve a chat» por voz
    assert res[
        "abrirSesionAbre"
    ]  # «Ver en el chat» / «ve a la conversación de X» siguen abriéndola
    assert res["errores"] == []
