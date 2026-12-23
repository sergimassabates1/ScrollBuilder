"""Imágenes en «Otra…» de las tarjetas de la Bandeja, en un navegador real.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta. Servidor real con uvicorn, un runner falso
y datos ficticios."""

from pathlib import Path
from typing import Any

from navegador import (
    RunnerFalso,
    carpeta_capturas,
    guion,
    png,
    requiere_playwright,
    servidor,
)

from bandeja.store import Store

pytestmark = requiere_playwright


def test_otra_adjunta_imagenes_en_la_lista_en_pc_y_en_movil(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    for tarea in ("PRJ-57", "PRJ-58"):
        store.set(
            "tasks",
            tarea,
            {
                "id": tarea,
                "scope": "demo",
                "title": f"Calidad {tarea}",
                "status": "blocked-question",
                "question": {
                    "id": "q1",
                    "to": "yo",
                    "text": f"¿Cambiamos de vía ({tarea})?",
                    "options": [
                        "A) Sí: cambiamos de vía y paramos la actual",
                        "B) No: seguimos con la vía actual",
                    ],
                },
            },
            None,
        )
    runner = RunnerFalso(store)
    carpeta = carpeta_capturas(tmp_path)
    png(carpeta / "captura-de-prueba.png", 3, 96, 64)
    with servidor(tmp_path, store, runner) as url:
        res: dict[str, Any] = guion("otro_adjuntos_navegador.js", url, carpeta, timeout=180)
    for pantalla in ("pc", "movil"):
        r = res[pantalla]
        assert r["ocultoAntes"] is True  # sin «Otra…» elegida no estorba
        assert r["visibleConOtra"] is True
        assert r["accept"] == "image/*"  # galería o cámara en el móvil
        assert r["subiendo"] == {
            "previa": True,
            "texto": "subiendo…",
        }  # vista previa local, sin emoji
        assert r["espera"] == "Espera a que acaben de subirse las imágenes."
        assert r["chip"] == "captura-de-prueba.png"
        assert r["desborde"] is False and r["errores"] == []
    for tarea in ("PRJ-57", "PRJ-58"):
        t = store.get("tasks", tarea)["data"]  # type: ignore[index]
        assert t["question"]["answer"] == "Mira la captura"
        (img,) = t["question"]["adjuntos"]
        assert img["tipo"] == "image/png" and img["nombre"] == "captura-de-prueba.png"
        assert "ruta" not in img  # nunca rutas del PC
        assert t["qlog"][-1]["adjuntos"] == [img]
    assert [len(a or []) for a in runner.adjuntos] == [1, 1]
