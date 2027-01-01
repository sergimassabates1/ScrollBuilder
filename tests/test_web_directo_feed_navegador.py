"""«En directo» y el Feed dicen el mismo número: cada pregunta de una consulta es una publicación, y
las tareas que ya salen en la lista no se cuentan dos veces.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.esperan_ayuda import Ayudante
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("con_tareas", [False, True], ids=["tres-preguntas", "mixto"])
def test_en_directo_cuenta_lo_que_ensena_el_feed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, con_tareas: bool
) -> None:
    store = Store(tmp_path / "t.db")
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    dos = [{"label": "Uno"}, {"label": "Dos"}]
    preguntas = [
        {"question": texto, "header": str(n), "options": dos}
        for n, texto in enumerate(("¿Color del botón?", "¿Tamaño de letra?", "¿Y el pie?"))
    ]
    store.set("scopes", "demo", {"name": "Demo", "type": "company"}, None)
    store.set("config", "main", {"focus": ["demo"]}, None)
    store.set("sessions", "s1", {"scope": "demo", "title": "Página", "createdAt": at}, None)
    pasos = [{"id": "t1", "pregunta": preguntas}]
    store.set("runs", "previo", {"session": "s1", "status": "done", "steps": pasos}, None)
    pendiente = {"run": "previo", "tool": "t1", "at": at}
    store.update("sessions", "s1", {"preguntaPendiente": pendiente}, 1)
    if con_tareas:
        base = {"scope": "demo", "createdAt": "2026-01-10T12:00:00Z"}
        suya = {"title": "Pide precio a la gestoría", "owner": "yo", "status": "frontier"}
        store.set("tasks", "D-1", {**base, **suya}, None)
        pregunta = {"id": "q1", "to": "yo", "text": "¿Abrimos ya?", "options": ["Sí", "No"]}
        duda = {"title": "Abrir la tienda", "owner": "demo-cto", "status": "blocked-question"}
        store.set("tasks", "Q-1", {**base, **duda, "question": pregunta}, None)
    monkeypatch.setattr(Ayudante, "de", lambda *_a: (False, None))

    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion("directo_feed_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == []
    for ancho in (res["movil"], res["pc"]):
        assert ancho["boton"] == 1
        assert ancho["cortada"] is False, ancho
        assert (ancho["feed"], ancho["filas"]) == ((5, 2) if con_tareas else (3, 0))
        dice = "2 aquí y 3 más en el Feed" if con_tareas else "3 cosas te esperan en el Feed"
        for lineas in (ancho["lineas"], ancho["trasRecargar"]):
            assert dice in lineas, lineas
