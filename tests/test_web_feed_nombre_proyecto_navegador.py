"""En la primera carga, la carta del Feed nombra el proyecto por su nombre, no por su id.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


def test_la_carta_nombra_el_proyecto_en_la_primera_carga(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "adjuntos_dir": tmp_path / "a",
            "visuales_dir": tmp_path / "v",
            "proyectos": {"otro": {"repo": str(tmp_path), "name": "Otro"}},
        }
    )
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    pregunta = {"to": "yo", "text": "¿Cambiamos?", "options": ["Sí", "No"], "at": at}
    tarea = {"scope": "otro", "status": "blocked-question", "title": "Cambiar"}
    store.set("tasks", "PRJ-1", {**tarea, "question": pregunta}, None)
    registro = Registro([extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("feed_nombre_proyecto_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == []
    assert res["tarde"] == [["Otro"]] * 6
    assert res["falla"][-1] == "Otro"
    # incluye entrar; sin límite en la lectura no salía ninguna carta (35 s medidos)
    assert res["colgadaUnaMs"] < 10_000
    assert res["colgadaSiempreMs"] < 10_000
    assert res["conCopia"] == 2
    assert res["contestada"] == 200
    assert store.get("tasks", "PRJ-1")["data"]["status"] != "blocked-question"
