"""Las tareas atascadas en un navegador: si algo se rompe aquí, la persona no ve qué está parado
ni puede desatascarlo.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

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
VIEJA = "2026-01-10T12:00:00Z"


@pytest.mark.parametrize(("ancho", "idioma"), [(390, "es"), (1280, "en"), (390, "en")])
def test_en_directo_dice_por_que_y_desatasca(tmp_path: Path, ancho: int, idioma: str) -> None:
    store = Store(tmp_path / "t.db")
    store.set("scopes", "demo", {"name": "Demo", "type": "company"}, None)
    store.set("roles", "demo-cto", {"name": "CTO", "scope": "demo"}, None)
    lane = {"by": "demo-cto", "where": "terminal", "beatAt": VIEJA}
    for tid, t in {
        "D-1": {"title": "Crear la API de acceso", "status": "running", "lane": lane},
        "D-2": {"title": "Migrar la base de datos", "status": "failed"},
        "D-3": {"title": "Proveedor antiguo", "status": "cancelled"},
        "D-4": {"title": "Cambiar de proveedor", "status": "pending", "blockedBy": ["D-3"]},
        "D-5": {
            "title": "Elegir el precio",
            "status": "blocked-question",
            "question": {"to": "demo-cos", "text": "¿Cuál?"},
        },
        "D-8": {"title": "Sacar la web", "status": "frontier", "kind": "plan-epic"},
        "D-81": {"title": "Escribir la portada", "status": "done", "epic": "D-8"},
        "D-9": {
            "title": "Arreglar el pago",
            "status": "frontier",
            "git": {"fase": "ci-roto", "atascada": True},
        },
    }.items():
        base = {"scope": "demo", "owner": "demo-cto", "createdAt": VIEJA, "updatedAt": VIEJA}
        store.set("tasks", tid, {**base, **t}, None)
    # Sin run ni latido, pero es un plan con tareas abiertas: la lista no lo enseña y la cifra
    # «sin proceso» tampoco puede contarlo
    for tid, t in {
        "D-6": {"title": "Sacar la app", "status": "running", "kind": "plan-epic", "lane": lane},
        "D-7": {"title": "Probar el acceso", "status": "frontier", "epic": "D-6"},
    }.items():
        store.set(
            "tasks", tid, {"scope": "demo", "owner": "demo-cto", "updatedAt": VIEJA, **t}, None
        )
    cfg = config(tmp_path)
    cfg.idioma = idioma
    previo = i18n.idioma()
    i18n.fijar(idioma)
    try:
        with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
            res = guion(
                "atascos_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=90,
                extra=[str(ancho), idioma],
            )
    finally:
        i18n.fijar(previo)
    es = idioma == "es"
    assert res["cifra"] == ("1 sin proceso" if es else "1 no process")
    assert res["fallida"] == "dx-sec-runs"
    sin_red = "Sin conexión: no se ha guardado." if es else "No connection: not saved."
    assert sin_red in res["sinRed"]
    assert res["titulo"] == ("Atascadas · 5" if es else "Stuck · 5")
    assert res["botones"] == (
        ["Devolver a la cola", "Reintentar", "Quitar el bloqueo", "Cerrar"]
        if es
        else ["Back to the queue", "Retry", "Remove the block", "Close"]
    )
    assert ("Proveedor antiguo" in res["porques"][2]) and res["cabe"]
    assert res["quedan"] == 3 and res["errores"] == [] and res["repetidas"] == 1
    assert res["aviso"] == ("D-8 cerrada" if es else "D-8 closed")
    epic = store.get("tasks", "D-8")
    assert epic and epic["data"]["status"] == "frontier"
    doc = store.get("tasks", "D-2")
    assert doc and doc["data"]["status"] == "frontier"
