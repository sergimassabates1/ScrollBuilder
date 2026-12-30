"""Volver atrás en el móvil: el botón de la página, atrás del sistema y arrastrar desde el borde izquierdo, sin perder el sitio.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import mazo_ext, objetivos_ext
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright


def test_volver_desde_cada_pantalla(tmp_path: Path) -> None:
    """Si falla, desde una tarea, una conversación o un proyecto no se vuelve a donde se estaba."""
    store = Store(tmp_path / "t.db")
    for i in range(14):
        tarea = {
            "title": f"Decidir el envase {i + 1}",
            "scope": "p0",
            "status": "blocked-question",
            "owner": "yo",
            "question": {"text": f"¿Qué envase usamos en el lote {i + 1}?", "to": "yo"},
        }
        store.set("tasks", f"T-{i}", tarea, None)
    otra = {"title": "Pedir presupuesto", "scope": "p0", "status": "frontier", "blockedBy": ["T-0"]}
    store.set("tasks", "T-99", otra, None)
    store.set("sessions", "s1", {"scope": "p0", "title": "Envases"}, None)
    run = {"session": "s1", "status": "done", "prompt": "¿Qué envases hay?", "steps": []}
    store.set("runs", "r1", run, None)
    base = config(tmp_path).model_dump(exclude_unset=True)
    base.pop("scopes", None)
    base["proyectos"] = {"p0": {"repo": str(tmp_path), "name": "Olivar"}}
    cfg = Config.model_validate(base)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("volver_navegador.js", url, carpeta_capturas(tmp_path), timeout=150)

    assert res.pop("errores") == []
    assert [k for k, bien in res.items() if bien is not True] == [], res
