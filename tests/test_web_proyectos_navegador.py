"""«Proyectos» y «Tus proyectos» en un navegador, a 1280 y a 375, en español y en inglés.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import i18n, mazo_ext, objetivos_cambiar, objetivos_ext
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright

NOMBRES = ["Olivar", "Nido", "Faro", "Taller", "Huerta", "Marea", "Brisa", "Trigal"]


def _iso(dias: float) -> str:
    return (datetime.now(UTC) - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _datos(store: Store) -> None:
    """Ocho proyectos: «Marea» (p5) lleva 20 días sin terminar nada y «Olivar» (p0) pregunta algo."""
    for i, nombre in enumerate(NOMBRES):
        objetivos_cambiar.cambiar(
            store,
            f"g{i}",
            {"scope": f"p{i}", "title": f"Vender {i + 1}0 cajas al mes", "due": "2030-01-31"},
            by="yo",
            motivo="prueba",
            origen="persona",
            ahora=datetime.now(UTC) - timedelta(days=30),
            if_version=None,
        )
        for n in range(5):
            hecha = n < 3
            tarea: dict[str, Any] = {
                "title": f"Paso {n + 1} de {nombre}",
                "scope": f"p{i}",
                "status": "done" if hecha else "frontier",
                "goal": f"g{i}",
                **({"doneAt": _iso(20 if i == 5 else 1)} if hecha else {}),
            }
            store.set("tasks", f"T-{i}{n}", tarea, None)
    pregunta = {
        "question": "¿Abro ya las reservas?",
        "header": "Reservas",
        "multiSelect": False,
        "options": [{"label": "Sí", "description": "Hoy."}, {"label": "No", "description": "-"}],
    }
    paso = {
        "type": "tool",
        "id": "t-s1",
        "name": "mcp__bandeja__preguntar",
        "input": {},
        "output": "ok",
        "pregunta": [pregunta],
    }
    store.set("sessions", "s1", {"scope": "p0", "title": "Reservas", "createdAt": _iso(0.1)}, None)
    run = {"session": "s1", "status": "done", "prompt": "x", "createdAt": _iso(0.1)}
    store.set("runs", "r1", {**run, "steps": [paso]}, None)
    store.update(
        "sessions", "s1", {"preguntaPendiente": {"run": "r1", "tool": "t-s1", "at": _iso(0.1)}}, 1
    )


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_proyectos_en_el_ordenador_y_en_el_movil(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, idioma: str
) -> None:
    """Si falla, el resumen tapa el Feed o sale en el móvil, o un cambio de objetivo se pierde."""
    store = Store(tmp_path / "t.db")
    _datos(store)
    repo = str(tmp_path)
    base = config(tmp_path).model_dump(exclude_unset=True)
    base.pop("scopes", None)
    base["proyectos"] = {f"p{i}": {"repo": repo, "name": n} for i, n in enumerate(NOMBRES)}
    cfg = Config.model_validate(base)
    cfg.idioma = idioma
    monkeypatch.setattr(i18n, "_idioma", idioma)
    monkeypatch.setenv("BANDEJA_IDIOMA", idioma)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion(
            "proyectos_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=150,
            extra=[idioma],
        )

    en = idioma == "en"
    assert res["errores"] == []
    assert res["lineas"] == ["Olivar", "Marea", "Nido"]  # los dos parados, delante
    assert res["ver"] == ("See all 8" if en else "Ver los 8")
    assert res["solapa"] is False and res["desborda"] is False
    assert res["bloques"] == 8 and res["lado_fuera_del_feed"] == 0
    assert res["tramos"] == [5, 3]
    assert res["avance"] == "60 %"
    nombres = ["Goals", "Brand", "Content", "Work", "Finance", "Lessons"] if en else None
    nombres = nombres or [
        "Objetivos",
        "Marca",
        "Contenido",
        "Trabajo",
        "Finanzas",
        "Aprendizajes",
    ]
    assert [p.rstrip("\u203a") for p in res["puertas"]] == nombres
    assert res["medida"].startswith("3 of 5 steps done" if en else "3 de 5 pasos hechos")
    assert res["te_espera"] == "¿Abro ya las reservas?"
    assert res["tras_recargar"][0] == "Vender 200 cajas"
    assert ("March 15" if en else "15 de marzo") in res["tras_recargar"][1]
    assert res["sigue_escrito"] == "Lo mío"
    assert "Desde otro sitio" in res["aviso"] and res["guardado"] == "Desde otro sitio"
    assert res["al_estrechar"] == 0 and res["movil_resumen"] == 0
    assert res["movil_desborda"] is False


def test_foco_borradores_y_lo_que_espera(tmp_path: Path) -> None:
    """Si falla, el teclado se queda sin sitio, se pierde lo escrito, cientos de pasos no se ven o
    una pregunta pospuesta lleva a un Feed vacío."""
    store = Store(tmp_path / "t.db")
    log = [{"at": _iso(30), "by": "yo", "cambio": "creado (mes, activo)"}]
    for i in range(3):
        titulo = "Vender más " * 14 if i == 2 else f"Meta {i}"
        meta = {"scope": f"p{i}", "title": titulo.strip(), "horizon": "mes", "log": log}
        store.set("goals", f"g{i}", meta, None)
    for n in range(300):
        tarea: dict[str, Any] = {
            "title": f"Paso {n}",
            "scope": "p1",
            "goal": "g1",
            "status": "done" if n < 150 else "frontier",
            **({"doneAt": _iso(1 if n == 7 else 2)} if n < 150 else {}),
        }
        store.set("tasks", f"T-{n}", tarea, None)
    pospuesta = {
        "title": "Reservas",
        "scope": "p0",
        "status": "blocked-question",
        "question": {"text": "¿Abro ya?", "to": "yo"},
        "snoozeUntil": _iso(-1),
    }
    store.set("tasks", "Q-1", pospuesta, None)
    repo = str(tmp_path)
    base = config(tmp_path).model_dump(exclude_unset=True)
    base.pop("scopes", None)
    base["proyectos"] = {f"p{i}": {"repo": repo, "name": NOMBRES[i]} for i in range(3)}
    cfg = Config.model_validate(base)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("proyectos_foco_navegador.js", url, carpeta_capturas(tmp_path), timeout=150)

    assert res["errores"] == []
    assert res["punto"]["punto"] is True
    assert res["lineas"] == ["Lo dejaste para más tarde", "Lo último: Paso 7", ""]
    assert res["barra"] == "50 %"
    assert res["foco_tras_cambio"] == "p1:cambiar"
    assert res["foco_tras_cancelar"] == "p1:cambiar"
    assert res["foco_en_otro"] == "p2:texto" and res["foco_tras_guardar"] == "p2:cambiar"
    assert res["borrador"] == ["A medio escribir", "A medio escribir"]
    assert res["largo"][0] > 120 and res["largo"][1] == "2030-05-20"
    assert "Q-1" in res["ficha"]
