"""Tocar un aviso abre el Feed en su publicación, nunca la carta a pantalla completa (el mazo).
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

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

from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


@sin_webkit("el WebKit de móvil del simulador no admite la rueda del ratón")
def test_el_aviso_abre_el_feed_en_su_publicacion(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    ahora = datetime.now(UTC)
    titulos = ("cobro", "guía", "portada", "precio", "correo", "vídeo", "logo", "informe")
    for i, titulo in enumerate(titulos):
        at = (ahora - timedelta(minutes=60 - i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        opciones = ["Sí, ahora", "Mejor la semana que viene", "No"]
        pregunta = {"to": "yo", "text": f"¿Cambiamos: {titulo}?", "options": opciones, "at": at}
        tarea = {"scope": "demo", "status": "blocked-question", "title": f"Cambiar: {titulo}"}
        store.set("tasks", f"PRJ-{i + 1}", {**tarea, "question": pregunta}, None)
    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion("aviso_abre_feed_navegador.js", url, carpeta_capturas(tmp_path))

    en_su_sitio = {"vista": "cartas", "mazo": False, "bajoLaBarra": True}
    assert res["errores"] == []
    assert res["cerrada"] == en_su_sitio
    assert res["otraVista"] == en_su_sitio
    assert res["porTarea"] == en_su_sitio
    assert res["habiaMazo"] == 1
    assert res["sobreMazo"] == en_su_sitio
    assert res["varias"] == ["cartas", False]
    assert [res["otraCarta"], res["trasAtras"]] == [1, 0]
    assert res["arriba"] == 0
