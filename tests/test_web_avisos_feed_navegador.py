"""El título de la pestaña y el icono dicen cuántas cosas nuevas hay en el Feed, también con la pestaña oculta y
sin permiso de avisos; y Ajustes ofrece instalar la app. Playwright para Node; sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from navegador import (
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    requiere_playwright,
    servidor,
    sin_webkit,
)
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from bandeja.extensiones import Extension, Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


@sin_webkit(
    "un iPhone sin la app instalada no tiene `Notification`, y este WebKit como iPhone tampoco"
)
def test_titulo_icono_y_ajustes(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    ahora = datetime.now(UTC)

    def hora(minutos: int) -> str:
        return (ahora - timedelta(minutes=minutos)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def resultado(tid: str, titulo: str) -> None:
        tarea = {"scope": "demo", "status": "done", "title": titulo, "pedida": hora(5)}
        store.set("tasks", tid, {**tarea, "deliverable": {"at": hora(5), "done": ["Listo"]}}, None)

    store.set("config", "feed_resultados", {"desde": hora(1440)}, None)
    resultado("PRJ-1", "Informe de ventas")
    resultado("PRJ-2", "Guía de inicio")

    async def nueva(_r: object) -> PlainTextResponse:
        resultado("PRJ-3", "Nueva portada")
        return PlainTextResponse("ok")

    cfg = config(tmp_path)
    prueba = Extension(nombre="prueba", rutas=lambda _n: [Route("/api/prueba/nueva", nueva)])
    registro = Registro([extension(cfg), prueba])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("avisos_feed_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == []
    assert not res["sinEntrar"].startswith("(")
    assert res["permiso"] != "granted"
    assert res["vistas"] and res["quedan"] == 2
    assert res["oculta"] and res["icono"][-1] == 1
    assert res["trasVolver"] and res["alVolver"] == 0
    assert res["barra"] == "2"  # la barra de abajo sigue diciendo cuántas quedan por contestar
    assert "Instalar la app" in res["ajustes"]
    assert res["instalada"] and res["botonFuera"]


@sin_webkit(
    "un iPhone sin la app instalada no tiene `Notification`, y este WebKit como iPhone tampoco"
)
def test_vienen_encendidos_y_se_pueden_apagar(tmp_path: Path) -> None:
    """Si hubiera que ir a Ajustes, casi nadie los encendería; y si al recargar volvieran solos,
    apagarlos no serviría."""
    store = Store(tmp_path / "t.db")
    hace = (datetime.now(UTC) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    pregunta = {"to": "yo", "text": "¿Azul o verde?", "options": ["Azul", "Verde"], "at": hace}
    tarea = {"scope": "demo", "status": "blocked-question", "title": "Color"}
    store.set("tasks", "PRJ-1", {**tarea, "question": pregunta}, None)
    cfg = config(tmp_path)
    registro = Registro([extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("avisos_encendidos_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == []
    assert res["alCargar"] == []  # sin un toque, el navegador no deja pedirlo
    assert res["primerToque"] == ["permiso", "suscribir", "probar"]
    assert res["encendido"] == "true"
    assert res["apagar"] == ["baja", "quitada", "false"]
    assert res["recargado"] == ["false"]  # apagados siguen apagados, sin volver a preguntar
    assert res["otraVez"] == "true"
    assert res["sinContestar"] == ["permiso", "false"]  # se pregunta una vez, no en cada toque
    assert res["falla"] == [
        "false",
        "No se han podido activar aquí. Enciéndelo para probar otra vez.",
    ]  # no le pide un permiso que ya dio
    assert res["reintento"] == "true"
    assert res["cortado"] == ["false"]  # sin llegar al PC aún no hay avisos
    assert res["vuelve"] == ["suscribir", "true"]  # al volver se repite sola, una vez, sin recargar
