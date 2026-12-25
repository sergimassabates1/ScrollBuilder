"""La ficha de una tarea que paraste, o que quedó en marcha sin nadie, tiene salida en un toque
(comprobado en un navegador real). Playwright para Node; sin él, se salta."""

from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def test_la_ficha_en_pausa_o_sin_nadie_tiene_salida(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    owner = config(tmp_path).owner_de("demo")
    for tid, titulo, estado, acaba in (
        ("DEM-1", "Ordenar las notas de la reunión", "frontier", "stopped"),
        ("DEM-2", "Preparar el resumen del mes", "running", "done"),
    ):
        sid = f"s{tid}"
        tarea = {"scope": "demo", "title": titulo, "owner": owner, "status": estado}
        lane = {"lane": {"by": owner, "bandejaSession": sid}} if estado == "running" else {}
        store.set("tasks", tid, {**tarea, **lane}, None)
        store.set("sessions", sid, {"scope": "demo", "title": titulo, "task": tid}, None)
        run = {"session": sid, "status": acaba, "createdAt": "2026-01-01T10:00:00.000Z"}
        store.set("runs", f"r{tid}", run, None)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res: dict[str, Any] = guion(
            "pausa_ficha_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    assert res["errores"] == []
    assert "En pausa: la paraste tú" in res["pausa"]["ficha"]
    assert res["pausa"]["botones"][-3:] == ["Que siga Claude", "La hago yo", "Cancelar tarea"]
    assert "Nadie la está trabajando ahora" in res["suelta"]["ficha"]
    assert res["suelta"]["botones"][-3:] == ["Que siga Claude", "La hago yo", "Cancelar tarea"]
    assert (
        "En pausa" not in res["tras"]["ficha"] and "Que siga Claude" not in res["tras"]["botones"]
    )
    pausada, suelta = store.get("tasks", "DEM-1"), store.get("tasks", "DEM-2")
    assert pausada and pausada["data"]["dadaAt"]
    assert suelta and suelta["data"]["status"] == "frontier" and suelta["data"]["owner"] == "yo"
