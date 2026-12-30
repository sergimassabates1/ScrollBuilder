"""La pregunta que tiene parado un proyecto lo dice y sale la primera en el Feed, a 375 y a 1280,
en español y en inglés.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from bandeja import i18n, mazo_ext, objetivos_cambiar, objetivos_ext
from bandeja.config import Config
from bandeja.extensiones import Extension, Registro
from bandeja.store import Store

pytestmark = requiere_playwright


def _iso(horas: float) -> str:
    return (datetime.now(UTC) - timedelta(hours=horas)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _datos(store: Store) -> None:
    """«Olivar» (p0) está parado y pregunta antes; «Nido» (p1) tiene algo en marcha y pregunta
    después, así que la suya es la más nueva."""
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
    marcha = {
        "title": "Cobros",
        "scope": "p1",
        "status": "running",
        "goal": "g1",
        "owner": "claude",
    }
    store.set("tasks", "T-1", {**marcha, "lane": {"beatAt": _iso(0)}}, None)
    _preguntar(store, "s1", "p0", 5.0)
    _preguntar(store, "s2", "p1", 1.0)


def _preguntar(store: Store, sid: str, scope: str, horas: float) -> None:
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


def _config(tmp_path: Path, idioma: str) -> Config:
    base = config(tmp_path)
    scopes = {
        s: base.scopes["demo"].model_copy(update={"name": n, "cwd": tmp_path})
        for s, n in (("p0", "Olivar"), ("p1", "Nido"))
    }
    return base.model_copy(update={"idioma": idioma, "scopes": scopes})


@pytest.mark.parametrize("idioma", ["es", "en"])
def test_la_que_para_un_proyecto_va_primero_y_lo_dice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, idioma: str
) -> None:
    """Si falla, la pregunta que tiene parado un proyecto queda debajo de otra y nadie lo nota."""
    monkeypatch.setattr(i18n, "_idioma", i18n.idioma())  # al acabar, el de antes
    cfg = _config(tmp_path, idioma)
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


def test_al_bajar_no_corta_lo_que_se_escribe_ni_deja_contestar_otra(tmp_path: Path) -> None:
    """Si el proyecto arranca y su pregunta baja, el teclado se cierra a media frase o el toque
    que iba a ella contesta la de al lado."""
    cfg = _config(tmp_path, "es")
    store = Store(tmp_path / "t.db")
    _datos(store)

    async def marcha(r: Request) -> PlainTextResponse:
        """Arranca (`si`) o termina (`no`) un trabajo en el proyecto parado."""
        previa = store.get("tasks", "T-2")
        tarea = {
            "title": "Web",
            "scope": "p0",
            "goal": "g0",
            "owner": "claude",
            "lane": {"beatAt": _iso(0)},
        }
        estado = "running" if r.path_params["si"] == "si" else "frontier"
        store.set("tasks", "T-2", {**tarea, "status": estado}, previa and previa["version"])
        return PlainTextResponse("ok")

    async def nueva(r: Request) -> PlainTextResponse:
        _preguntar(store, "s3", "p1", 0.0)
        return PlainTextResponse("ok")

    rutas = [Route("/api/prueba/marcha/{si}", marcha), Route("/api/prueba/nueva", nueva)]
    prueba = Extension(nombre="prueba", rutas=lambda _n: rutas)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg), prueba])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion(
            "pregunta_que_para_navegador.js", url, carpeta_capturas(tmp_path), extra=["baja"]
        )

    assert res["errores"] == []
    assert res["escribiendo"] == {
        "foco": True,
        "texto": "Hola, sigo",
        "orden": ["c:t-s2", "c:t-s1"],
    }
    assert res["toque"] == ["c:t-s2", "c:t-s1"]  # las dos siguen: no se ha contestado ninguna
    assert res["bajado"] > 0
    assert res["colada"] == ["c:t-s1", "c:t-s3", "c:t-s2"]
