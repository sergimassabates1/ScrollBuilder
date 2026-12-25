"""Al contestar en el Feed, el post sale y el de abajo ocupa su sitio, sin que la vista suba.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


def _sembrar(store: Store, n: int) -> None:
    """`n` preguntas de conversaciones, cada una una carta del Feed."""
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    opciones = [
        {"label": "Publicar ya", "description": "Sale hoy con el texto actual"},
        {"label": "Esperar al lunes", "description": "Se revisa el texto antes"},
        {"label": "No publicar", "description": "Se descarta"},
    ]
    for k in range(1, n + 1):
        texto = f"Pregunta {k}: ¿publicamos la página de precios esta semana o esperamos?"
        pregunta = [{"question": texto, "header": "Decisión", "options": opciones}]
        store.set("sessions", f"s{k}", {"scope": "demo", "title": f"C{k}", "createdAt": at}, None)
        paso = {"id": f"t{k}", "pregunta": pregunta}
        store.set("runs", f"r{k}", {"session": f"s{k}", "status": "done", "steps": [paso]}, None)
        pendiente = {"run": f"r{k}", "tool": f"t{k}", "at": at}
        store.update("sessions", f"s{k}", {"preguntaPendiente": pendiente}, 1)


def test_al_contestar_el_siguiente_ocupa_su_sitio(tmp_path: Path) -> None:
    """Si al contestar la vista sube (la lista se queda corta y el navegador recorta el scroll), o
    deshacer no devuelve la carta a su sitio, quien contesta pierde el punto en el que leía."""
    store = Store(tmp_path / "t.db")
    _sembrar(store, 4)  # con cuatro, lo que queda debajo de la segunda no llena la pantalla
    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion("feed_salida_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == []
    for caso in ("normal", "quieto"):  # con animación y con movimiento reducido, el mismo final
        assert abs(res[caso]["siguiente"]) <= 2, caso
    assert res["normal"]["efecto"] == 2 and res["quieto"]["restos"] == 0
    assert abs(res["deshecho"]["carta"]) <= 2 and abs(res["deshecho"]["siguiente"]) <= 2
    assert res["a_medias"] == {"restos": 0, "desvio": 0, "copias": 1}
    assert abs(res["dentro"]) <= 2  # se había bajado dentro de él: el siguiente, bajo la barra
    assert abs(res["dos"]) <= 2
    assert abs(res["fuera"]) <= 2  # contestada en otro dispositivo: lo que se lee no se mueve
    assert res["vacio"] == 1 and res["ultima"] == 2


def test_mover_el_scroll_a_media_salida_no_hace_saltar_la_vista(tmp_path: Path) -> None:
    """Si el hueco que sostiene el sitio se recoge mientras los posts aún suben (su desplazamiento
    alarga la lista), al acabar la vista salta hacia arriba: basta un roce al contestar cerca del final."""
    store = Store(tmp_path / "t.db")
    _sembrar(store, 12)
    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        carpeta = carpeta_capturas(tmp_path)
        res = guion("feed_salida_navegador.js", url, carpeta, extra=["roce"])

    assert res["errores"] == []
    assert abs(res["roce"]) <= 2
