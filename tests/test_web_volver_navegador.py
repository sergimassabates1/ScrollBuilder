"""Volver atrás en el móvil: el botón de la página, atrás del sistema y arrastrar desde el borde izquierdo, sin perder el sitio.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import integraciones_ext, mazo_ext, objetivos_ext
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


def test_los_botones_del_feed_no_sacan_de_la_app_ni_se_pierde_lo_escrito(tmp_path: Path) -> None:
    """Si falla, «atrás» desde una conversación abierta en el Feed sale de la app, el gesto tira lo
    escrito o recargar deja entradas que no llevan a ningún sitio."""
    store = Store(tmp_path / "t.db")
    for i, titulo in enumerate(["Sin conversación", "Con conversación", "Otra"]):
        tarea = {
            "title": titulo,
            "scope": "p0",
            "status": "blocked-question",
            "owner": "yo",
            "question": {"text": f"¿Pregunta {i}?", "to": "yo"},
        }
        store.set("tasks", f"T-{i}", tarea, None)
    propia = {"title": "Mía", "scope": "p0", "status": "frontier", "owner": "yo", "desc": "Vieja"}
    store.set("tasks", "T-9", propia, None)
    store.set("sessions", "s1", {"scope": "p0", "title": "Envases", "task": "T-1"}, None)
    paso = {
        "type": "tool",
        "id": "t-s2",
        "name": "mcp__bandeja__preguntar",
        "input": {},
        "output": "ok",
        "pregunta": [
            {
                "question": "¿Abro ya las reservas?",
                "header": "Reservas",
                "multiSelect": False,
                "options": [{"label": "Sí", "description": "Hoy."}],
            }
        ],
    }
    pendiente = {"run": "r2", "tool": "t-s2", "at": "2026-01-01T00:00:00Z"}
    sesion = {"scope": "p0", "title": "Reservas", "preguntaPendiente": pendiente}
    store.set("sessions", "s2", sesion, None)
    run = {"session": "s2", "status": "done", "prompt": "x", "steps": [paso]}
    store.set("runs", "r2", run, None)
    base = config(tmp_path).model_dump(exclude_unset=True)
    base.pop("scopes", None)
    base["proyectos"] = {"p0": {"repo": str(tmp_path), "name": "Olivar"}}
    cfg = Config.model_validate(base)
    registro = Registro(
        [mazo_ext.extension(cfg), objetivos_ext.extension(cfg), integraciones_ext.extension(cfg)]
    )
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("volver_feed_navegador.js", url, carpeta_capturas(tmp_path), timeout=180)

    assert res.pop("errores") == []
    assert [k for k, bien in res.items() if bien is not True] == [], res
