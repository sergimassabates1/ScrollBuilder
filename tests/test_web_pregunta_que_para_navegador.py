"""La pregunta que tiene parado un proyecto lo dice y sale la primera en el Feed, a 375 y a 1280,
en español y en inglés.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import i18n, mazo_ext, objetivos_cambiar, objetivos_ext
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright


def _iso(horas: float) -> str:
    return (datetime.now(UTC) - timedelta(hours=horas)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _datos(store: Store) -> None:
    """«Nido» (p1) tiene algo en marcha y pregunta antes; «Olivar» (p0) está parado y pregunta
    después, así que su pregunta es la más nueva."""
    for i in range(2):
        objetivos_cambiar.cambiar(
            store,
            f"g{i}",
            {"scope": f"p{i}", "title": "Vender 10 cajas al mes", "due": "2030-01-31"},
            by="yo",
            motivo="prueba",
            origen="persona",
            ahora=datetime.now(UTC) - timedelta(days=30),
            if_version=None,
        )
    marcha = {"title": "Cobros", "scope": "p1", "status": "running", "goal": "g1"}
    store.set("tasks", "T-1", {**marcha, "lane": {"beatAt": _iso(0)}}, None)
    for sid, scope, horas in (("s1", "p0", 1.0), ("s2", "p1", 5.0)):
        at = _iso(horas)
        pregunta = {
            "question": f"¿Abro ya las reservas ({scope})?",
            "header": "Reservas",
            "multiSelect": False,
            "options": [
                {"label": "Sí", "description": "Hoy."},
                {"label": "No", "description": "-"},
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
        store.set("sessions", sid, {"scope": scope, "title": "Reservas", "createdAt": at}, None)
        run = {"session": sid, "status": "done", "prompt": "x", "createdAt": at, "steps": [paso]}
        store.set("runs", f"r-{sid}", run, None)
        pendiente = {"run": f"r-{sid}", "tool": f"t-{sid}", "at": at}
        store.update("sessions", sid, {"preguntaPendiente": pendiente}, 1)


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_la_que_para_un_proyecto_va_primero_y_lo_dice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, idioma: str
) -> None:
    """Si falla, la pregunta que tiene parado un proyecto queda debajo de otra y nadie lo nota."""
    monkeypatch.setattr(i18n, "_idioma", i18n.idioma())  # al acabar, el de antes
    base = config(tmp_path)
    scopes = {
        s: base.scopes["demo"].model_copy(update={"name": n, "cwd": tmp_path})
        for s, n in (("p0", "Olivar"), ("p1", "Nido"))
    }
    cfg = base.model_copy(update={"idioma": idioma, "scopes": scopes})
    store = Store(tmp_path / "t.db")
    _datos(store)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion(
            "pregunta_que_para_navegador.js", url, carpeta_capturas(tmp_path), extra=[idioma]
        )

    assert res["errores"] == []
    frase = {
        "es": "espera tu respuesta para seguir",
        "en": "is waiting for your answer to continue",
    }[idioma]
    for ancho in (375, 1280):
        (primera, dice), (segunda, calla) = res[f"antes_{ancho}"]
        assert (primera, segunda) == ("c:t-s1", "c:t-s2")
        assert frase in dice and calla == ""
        assert res[f"dentro_{ancho}"]
    assert res["despues"] == ["c:t-s2"]
