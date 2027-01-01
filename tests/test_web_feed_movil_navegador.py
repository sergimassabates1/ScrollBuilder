"""El Feed cuando no puede con todo, en un navegador real y sin más extensiones: si le falta una pieza,
«Bandeja» vuelve para poder contestar; y su «⋯» solo se ve si tiene algo dentro.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from typing import Any

import pytest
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


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("feed_movil")
    store = Store(tmp / "t.db")
    at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    for tid, titulo in (("PRJ-1", "Activar el cobro"), ("PRJ-2", "Publicar la guía")):
        pregunta = {"to": "yo", "text": f"¿{titulo}?", "options": ["Sí", "No"], "at": at}
        tarea = {"scope": "demo", "status": "blocked-question", "title": titulo}
        store.set("tasks", tid, {**tarea, "question": pregunta}, None)
    detalle = {
        "por_que": {
            "tipo": "estrategia",
            "texto": "Cambia lo que paga cada cliente y no se puede deshacer sin avisarles.",
        },
        "desbloquea": "La página de precios",
        # largo a propósito: hay algo que desplegar
        "si_no": "Se queda como está, con el precio de siempre y sin avisar a nadie. " * 4,
    }
    tres = [
        {"label": "Subirlo ahora (Recomendada)", "description": "Más margen desde enero."},
        {"label": "Esperar a marzo", "description": "Sin quejas."},
        {"label": "Solo a clientes nuevos", "description": "Nadie de hoy paga más."},
    ]
    si_no = [{"label": "Sí (Recomendada)"}, {"label": "No"}]
    for sid, texto, opciones in (
        ("tres", "¿Qué hacemos con el precio?", tres),
        ("sino", "¿Publicamos la guía?", si_no),
    ):
        pregunta = {"question": texto, "header": "Precio", "options": opciones, **detalle}
        paso = {"id": f"t-{sid}", "pregunta": [pregunta]}
        store.set("sessions", sid, {"scope": "demo", "title": "Charla", "createdAt": at}, None)
        store.set("runs", f"r-{sid}", {"session": sid, "status": "done", "steps": [paso]}, None)
        pendiente = {"run": f"r-{sid}", "tool": f"t-{sid}", "at": at}
        store.update("sessions", sid, {"preguntaPendiente": pendiente}, 1)
    registro = Registro([extension(config(tmp))])
    with servidor(tmp, store, RunnerFalso(store), registro=registro) as url:
        return guion("feed_a_medias_navegador.js", url, carpeta_capturas(tmp))


@sin_webkit("sin `PushManager` (iPhone sin instalar) la web no escucha al service worker")
@pytest.mark.parametrize("pieza", ["mazo-puro.js", "cartas-puro.js"])
def test_con_el_feed_a_medias_se_contesta_en_la_bandeja(res: dict[str, Any], pieza: str) -> None:
    assert res[pieza]["vista"] == "bandeja"
    assert res[pieza]["preguntas"] > 0
    assert res[pieza]["avisos"] == ["bandeja"] * 3  # enlace de aviso (dos) y aviso agrupado


def test_el_menu_del_feed_solo_se_ve_con_algo_dentro(res: dict[str, Any]) -> None:
    movil = {
        k: v
        for k, v in res["menu_390"].items()
        if k not in ("cabe", "seSalen", "verMas", "desplegar")
    }
    assert movil == {"errores": [], "vacio": False, "conPospuesta": True}
    assert res["menu_1280"]["errores"] == []


@pytest.mark.parametrize("ancho", [390, 1280])
def test_el_menu_de_un_post_junto_al_borde_de_abajo_se_ve_entero(
    res: dict[str, Any], ancho: int
) -> None:
    assert res[f"menu_{ancho}"]["cabe"] == [{"pegado": True, "dentro": True}] * 2


@pytest.mark.parametrize("ancho", [390, 1280])
def test_en_una_pantalla_baja_ningun_post_plegado_se_sale(res: dict[str, Any], ancho: int) -> None:
    assert res[f"menu_{ancho}"]["seSalen"] == []


@pytest.mark.parametrize("ancho", [390, 1280])
def test_ver_mas_va_al_final_del_texto_y_el_detalle_no_ocupa(
    res: dict[str, Any], ancho: int
) -> None:
    ver_mas = res[f"menu_{ancho}"]["verMas"]
    assert ver_mas and set(ver_mas) == {True}, ver_mas
    assert res[f"menu_{ancho}"]["desplegar"] == [True, True, "Ver menos", 0, "Ver más"]
