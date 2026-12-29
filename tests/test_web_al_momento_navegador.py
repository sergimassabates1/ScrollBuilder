"""Contestar en el Feed se ve al momento en «Proyectos», y cada proyecto tiene siempre su nombre
y un solo color. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import mazo_ext, objetivos_cambiar, objetivos_ext
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import DELETE, Store

pytestmark = requiere_playwright

PROYECTOS = {"olivar": "Olivar", "nido": "Nido", "marea": "Marea"}


def _iso(dias: float) -> str:
    return (datetime.now(UTC) - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _datos(store: Store) -> None:
    """Solo «Olivar» está parado, y solo porque pregunta algo."""
    for sid, nombre in PROYECTOS.items():
        objetivos_cambiar.cambiar(
            store,
            f"g-{sid}",
            {"scope": sid, "title": f"Vender cajas de {nombre}", "due": "2030-01-31"},
            by="yo",
            motivo="prueba",
            origen="persona",
            ahora=datetime.now(UTC) - timedelta(days=1),
            if_version=None,
        )
        tarea = {"title": f"Paso de {nombre}", "scope": sid, "goal": f"g-{sid}"}
        store.set("tasks", f"T-{sid}", {**tarea, "status": "done", "doneAt": _iso(1)}, None)
    for sid, titulo in (("olivar", "Reservas"), ("nido", "Envíos")):
        if sid == "nido":  # un aviso: otra publicación en el Feed, que no espera respuesta
            paso = {"type": "text", "text": "Hecho."}
        else:
            pregunta = {
                "question": "¿Abro ya las reservas?",
                "header": titulo,
                "multiSelect": False,
                "options": [
                    {"label": "Abrir hoy", "description": "Ya."},
                    {"label": "El lunes", "description": "Con calma."},
                    {"label": "En marzo", "description": "Más tarde."},
                ],
            }
            paso = {
                "type": "tool",
                "id": f"t-{sid}",
                "name": "mcp__bandeja__preguntar",
                "input": {},
                "output": "ok",
                "pregunta": [pregunta],
            }
        ses = f"s-{sid}"
        store.set("sessions", ses, {"scope": sid, "title": titulo, "createdAt": _iso(0.1)}, None)
        run = {"session": ses, "status": "done", "prompt": "x", "createdAt": _iso(0.1)}
        store.set("runs", f"r-{sid}", {**run, "steps": [paso]}, None)
        if sid == "olivar":
            pendiente = {"run": f"r-{sid}", "tool": f"t-{sid}", "at": _iso(0.1)}
            store.update("sessions", ses, {"preguntaPendiente": pendiente}, 1)


class _Runner(RunnerFalso):
    """Como el de verdad: la respuesta cierra la pregunta de su conversación."""

    async def start(self, session_id: str, prompt: str, *a: Any, **k: Any) -> str:
        rid = await super().start(session_id, prompt, *a, **k)
        doc = self.store.get("sessions", session_id)
        assert doc is not None
        self.store.update(
            "sessions", session_id, {"preguntaPendiente": {DELETE: True}}, doc["version"]
        )
        return rid


def _config(tmp_path: Path) -> Config:
    base = config(tmp_path).model_dump(exclude_unset=True)
    base.pop("scopes", None)
    base["proyectos"] = {s: {"repo": str(tmp_path), "name": n} for s, n in PROYECTOS.items()}
    return Config.model_validate(base)


def test_contestar_se_ve_al_momento_y_el_logo_no_cambia(tmp_path: Path) -> None:
    """Si falla, tras contestar «Proyectos» sigue pidiendo la respuesta, o el Feed enseña el id de
    un proyecto por su nombre, o su logo cambia de color de una pantalla a otra."""
    store = Store(tmp_path / "t.db")
    _datos(store)
    cfg = _config(tmp_path)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("al_momento_navegador.js", url, carpeta_capturas(tmp_path), timeout=280)

    print("tiempos (ms):", res["tiempos"])
    assert res["errores"] == []
    assert res["antes"]["punto"] and res["antes"]["aviso"] and res["antes"]["lado"] == "Parado"
    assert res["fallos"] == []  # cada cambio, en 2 s o menos
    assert res["sin_enviar"] == 1 and res["sin_enviar_movil"] == 1  # la respuesta no sale antes
    assert len(res["aperturas"]) == 20
    for vista in res["aperturas"]:
        assert set(vista["feed"]) <= set(PROYECTOS.values()) and "Olivar" in vista["feed"]
        assert vista["lado"] == sorted(PROYECTOS.values())
        assert vista["colorFeed"] == vista["colorLado"] == vista["colorProyectos"]
    assert len({v["colorFeed"] for v in res["aperturas"]}) == 1


@pytest.mark.parametrize(("ancho", "alto"), [(1280, 800), (375, 667)])
def test_sin_red_no_se_da_por_contestado(tmp_path: Path, ancho: int, alto: int) -> None:
    """Si falla, «Proyectos» dice «Avanza» con la respuesta sin salir del dispositivo y el PC
    esperándola, o sigue diciéndolo cuando otra pestaña se fue sin enviarla."""
    store = Store(tmp_path / "t.db")
    _datos(store)
    for n in range(11):  # más de las que se listan
        tarea = {"title": f"Duda {n}", "scope": "marea", "status": "blocked-question"}
        store.set("tasks", f"Q-{n}", {**tarea, "question": {"text": f"¿{n}?", "to": "yo"}}, None)
    duda = {"title": "Duda", "scope": "nido", "status": "blocked-question"}
    store.set("tasks", "Q-nido", {**duda, "question": {"text": "¿Envío?", "to": "yo"}}, None)
    cfg = _config(tmp_path)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    with servidor(tmp_path, store, _Runner(store), registro=registro, cfg=cfg) as url:
        res = guion(
            "al_momento_sin_red_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=200,
            extra=[str(ancho), str(alto)],
        )

    print("tiempos (ms):", res["tiempos"])
    assert res["errores"] == []
    assert res["fallos"] == []
    assert res["pendientes"] == [1, 1, 0]  # ni al cerrar ni sin red llega; con red, sí
    assert res["diez_contestadas"] is True  # quedan más de las que viajan en la lista
