"""Los repintados frente a los campos con el cursor, en un navegador real. Playwright para Node
(`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def test_el_repintado_respeta_el_campo_y_un_campo_olvidado_no_congela_la_vista(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "t.db")
    at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    pregunta = [{"question": "¿Qué color?", "header": "Color", "multiSelect": False,
                 "options": [{"label": o, "description": "Una."} for o in ("Azul", "Verde")]}]  # fmt: skip
    store.set("sessions", "s1", {"scope": "demo", "title": "Charla", "started": True}, None)
    paso = {"id": "q1", "pregunta": pregunta}
    run = {"session": "s1", "status": "done", "createdAt": at, "steps": [paso]}
    store.set("runs", "r1", run, None)
    doc = store.get("sessions", "s1")
    assert doc is not None
    pend = {"run": "r1", "tool": "q1", "at": at}
    store.update("sessions", "s1", {"preguntaPendiente": pend}, doc["version"])
    tarea = {"title": "Llamar al proveedor", "scope": "demo", "owner": "yo", "status": "frontier"}
    store.set("tasks", "T-1", tarea, None)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res: dict[str, Any] = guion(
            "repintado_campos_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    assert res["fecha"] == [True, True], res
    assert res["trasSalir"] == "1", res  # al salir del campo se pone al día
    assert int(res["despues"]) == int(res["antes"]) + 1, res
    assert res["nota"] == ["pq-nota", "hola", 2], res
    assert res["fechaMedia"] == [True, True, True], res
    assert (res["acentoNota"], res["acentoBuscador"]) == ("café", "café"), res
    assert res["buscador"] == [True, True], res
    assert res["filtra"] == ["q", "zzzz", False], res
    assert res["errores"] == []
