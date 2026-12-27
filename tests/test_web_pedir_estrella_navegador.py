"""La estrella, en un navegador real: sale a la quinta carta contestada, solo en el Feed, sin tapar
nada y una vez. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.pedir_estrella import TRAS_RESPUESTAS, apuntar
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("ancho", [390, 1280])
def test_sale_a_la_quinta_en_el_feed_y_no_tapa_nada(tmp_path: Path, ancho: int) -> None:
    store = Store(tmp_path / "t.db")
    ahora = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    for n in range(1, 8):
        pregunta = {"to": "yo", "text": f"¿Color {n}?", "options": ["Azul", "Verde"], "at": ahora}
        tarea = {"scope": "demo", "status": "blocked-question", "title": f"Color {n}"}
        store.set("tasks", f"PRJ-{n}", {**tarea, "question": pregunta}, None)
    for n in ("uno", "dos"):
        aviso = {"question": f"Aviso {n}.", "header": "Aviso", "informativo": True}
        store.set("sessions", n, {"scope": "demo", "title": n, "createdAt": ahora}, None)
        pasos = [{"id": f"t-{n}", "pregunta": [aviso]}]
        store.set("runs", f"r-{n}", {"session": n, "status": "done", "steps": pasos}, None)
        pendiente = {"run": f"r-{n}", "tool": f"t-{n}", "at": ahora}
        store.update("sessions", n, {"preguntaPendiente": pendiente}, 1)

    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion(
            "pedir_estrella_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=150,
            extra=[str(ancho)],
        )

    assert res["errores"] == []
    assert res["cuarta"] == 0  # ni «Visto» ni «No me importa» cuentan
    assert res["mirando"] == 0  # la quinta, con el Feed delante: no aparece ni mueve las cartas
    assert res["movido"] <= 2, res["movido"]
    assert res["fuera"] == 0
    assert res["sale"] == {
        "enElFeed": True,
        "flota": False,
        "pisa": [],
        "rol": "status",
        "tabs": res["sale"]["tabs"],
    }
    assert res["sale"]["tabs"] <= 12
    assert res["otro"] == 0  # el otro aparato, que también la tenía pendiente, no la enseña
    assert res["cerrada"] == {"tarjetas": 0, "foco": True}
    assert res["despues"] == 0


@pytest.mark.parametrize("modo", ["a_la_vez", "falla"])
def test_dos_aparatos_a_la_vez_y_sin_poder_apuntar(tmp_path: Path, modo: str) -> None:
    store = Store(tmp_path / "t.db")
    for _ in range(TRAS_RESPUESTAS):
        apuntar(store)
    pregunta = {"to": "yo", "text": "¿Color?", "options": ["Azul", "Verde"], "at": "2026-01-01"}
    tarea = {"scope": "demo", "status": "blocked-question", "title": "Color", "question": pregunta}
    store.set("tasks", "PRJ-1", tarea, None)
    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion(
            "pedir_estrella_dos_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=150,
            extra=[modo],
        )

    assert res["errores"] == []
    if modo == "a_la_vez":
        assert sorted(res["tarjetas"]) == [0, 1]
    else:
        assert res["tarjetas"] == [0, 0]
        assert res["intentos"] <= 3  # en 10 s, con espera creciente
        assert res["consultas"] <= 3
