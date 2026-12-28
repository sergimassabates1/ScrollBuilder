"""«Traer ahora» y «Deshacer» de lo pospuesto, en un navegador real. Playwright para Node
(`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


def test_traer_ahora_y_deshacer_quitan_la_posposicion(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    luego = (datetime.now(UTC) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    base = {"scope": "demo", "owner": "yo", "status": "frontier"}
    for tid, titulo in (
        ("T-1", "Llamar al proveedor"),
        ("T-3", "Revisar la factura"),
        ("T-4", "Ordenar las notas"),
    ):
        store.set("tasks", tid, {**base, "title": titulo, "snoozeUntil": luego}, None)
    recordatorio = {
        **base,
        "kind": "recordatorio",
        "title": "Renovar el dominio",
        "recordatorio": {"recordarEl": "2020-01-01T09:00:00Z"},
        "snoozeUntil": luego,
    }
    store.set("tasks", "T-2", recordatorio, None)
    pregunta = {
        "to": "yo",
        "text": "¿Qué dominio?",
        "options": ["A) uno.example", "B) dos.example"],
    }
    decision = {
        "scope": "demo",
        "status": "blocked-question",
        "title": "Elegir el dominio",
        "question": pregunta,
    }
    store.set("tasks", "T-5", decision, None)
    store.set("config", "feed_piezas", {"activas": True}, None)  # el recordatorio, en «Pospuestas»
    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res: dict[str, Any] = guion("traer_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == [], res
    assert res["antes"] == ["T-1", "T-2", "T-3", "T-4"], res
    assert res["tarea"] == [[["T-1", None]], ["T-2", "T-3", "T-4"]], res
    assert res["recordatorio"] == [[["T-2", None]], ["T-3", "T-4"]], res
    assert res["lote"] == [[["T-3", None], ["T-4", None]], []], res
    for clave, tid in (("mazo", "T-5"), ("avisado", "T-2")):
        enviada, deshecha = res[clave]
        assert enviada == [[[tid, "fecha"]], [tid]], res
        assert deshecha == [[[tid, None]], []], res
