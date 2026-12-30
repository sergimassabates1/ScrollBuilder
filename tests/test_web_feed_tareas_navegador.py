"""En el Feed, el id de una tarea se toca y abre su ficha, como en el chat.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import mazo_ext
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright


def test_la_tarea_que_nombra_una_publicacion_se_abre(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    tarea = {"title": "Cambiar el logo de la portada", "scope": "demo", "status": "frontier"}
    store.set("tasks", "DEM-7", tarea, None)
    aviso = [{"question": "DEM-7 ya está lista.", "header": "Aviso", "informativo": True}]
    store.set("sessions", "s1", {"scope": "demo", "title": "Portada", "createdAt": at}, None)
    paso = {"id": "t1", "pregunta": aviso}
    store.set("runs", "r1", {"session": "s1", "status": "done", "steps": [paso]}, None)
    pendiente = {"run": "r1", "tool": "t1", "at": at}
    store.update("sessions", "s1", {"preguntaPendiente": pendiente}, 1)

    registro = Registro([mazo_ext.extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion("feed_tareas_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == []
    assert "DEM-7" in res["enlaces"]
