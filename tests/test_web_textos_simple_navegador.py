"""Los textos y entradas del modo simple (SB-660), en un navegador real a 375 y 1280, en español y en
inglés. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import mazo_ext
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright


def _correr(tmp: Path, idioma: str, caso: str) -> dict[str, Any]:
    store = Store(tmp / "t.db")
    store.set("scopes", "demo", {"name": "Guardería Sol", "color": "#2a78d6"}, None)
    if caso == "preguntas":
        for i in (1, 2, 3):
            pregunta = {"to": "yo", "text": f"¿Pregunta {i}?", "options": ["Sí", "No"]}
            tarea = {"scope": "demo", "status": "blocked-question", "title": f"Precio {i}"}
            store.set("tasks", f"PRJ-{i}", {**tarea, "question": pregunta}, None)
    cfg = config(tmp).model_copy(update={"idioma": idioma})
    registro = Registro([mazo_ext.extension(cfg)])
    with servidor(tmp, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        # con el servidor ya en pie: al arrancar da por cortados los turnos que encuentra
        if caso == "en_marcha":
            ahora = datetime.now(UTC).isoformat()
            turno = {"status": "running", "at": ahora}
            store.set("sessions", "s1", {"scope": "demo", "title": "Web", "lastRun": turno}, None)
            store.set(
                "runs", "r1", {"session": "s1", "status": "running", "createdAt": ahora}, None
            )
        return guion("textos_simple_navegador.js", url, carpeta_capturas(tmp), extra=[idioma, caso])


TEXTOS = {
    "es": {
        "cabecera": "Feed · 3 decisiones",
        "marcha": "Nada que decidir. Claude sigue",
        "quieto": "No queda nada por contestar. Lo que llegue aparece aquí.",
        "entradas": ["Tareas", "Modelos", "Permisos"],
        "titulos": ("Permisos concedidos para siempre", "Modelos"),
    },
    "en": {
        "cabecera": "Feed · 3 decisions",
        "marcha": "Nothing to decide. Claude carries on",
        "quieto": "Nothing left to answer.",
        "entradas": ["Tasks", "Models", "Permissions"],
        "titulos": ("Permissions granted forever", "Models"),
    },
}


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_con_decisiones_se_cuentan_y_ajustes_se_abre_por_su_sitio(
    tmp_path: Path, idioma: str
) -> None:
    r, t = _correr(tmp_path, idioma, "preguntas"), TEXTOS[idioma]
    assert r["errores"] == []
    for ancho in ("375", "1280"):
        v = r[ancho]
        assert v["cabecera"] == t["cabecera"] and v["cabe"] and v["vacio"] == ""
        assert set(t["entradas"]) <= set(v["avanzado"])
        assert v["atras"] == "cartas"
        for sitio, titulo in zip(("permisos", "modelos"), t["titulos"], strict=True):
            visto = v[sitio]
            assert visto["toques"] == 2 and visto["titulo"].startswith(titulo), visto
            assert visto["arriba"] is not None and 0 <= visto["arriba"] < visto["alto"] / 2, visto


@pytest.mark.parametrize("idioma", ["es", "en"])
@pytest.mark.parametrize(("caso", "clave"), [("en_marcha", "marcha"), ("quieto", "quieto")])
def test_sin_decisiones_claude_sigue_solo_con_algo_en_marcha(
    tmp_path: Path, idioma: str, caso: str, clave: str
) -> None:
    r = _correr(tmp_path, idioma, caso)
    assert r["errores"] == []
    for ancho in ("375", "1280"):
        assert r[ancho]["cabecera"] == "Feed"
        assert r[ancho]["vacio"].startswith(TEXTOS[idioma][clave]), r[ancho]
