"""Las piezas del Feed llegan a la pantalla: la carta del recordatorio, los pulgares y la hoja «Más tarde».

Si la web deja de cargarlas, el servidor y sus tests siguen en verde; solo se ve en un navegador.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import mazo_ext, objetivos_ext, recordatorios
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("barra", ["clasica", "sencilla"])
def test_el_feed_ensena_el_recordatorio_y_los_pulgares(tmp_path: Path, barra: str) -> None:
    store = Store(tmp_path / "t.db")
    ayer = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    tid, datos = recordatorios.nuevo(store, titulo="Renovar el dominio", cuando=ayer, scope="demo")
    store.set("tasks", tid, datos, None)
    # un aviso que solo se da por visto: lleva los pulgares
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    aviso = [
        {"question": "La página ya se ve en el móvil.", "header": "Aviso", "informativo": True}
    ]
    store.set("sessions", "s1", {"scope": "demo", "title": "Página", "createdAt": at}, None)
    paso = {"id": "t1", "pregunta": aviso}
    store.set("runs", "r1", {"session": "s1", "status": "done", "steps": [paso]}, None)
    pendiente = {"run": "r1", "tool": "t1", "at": at}
    store.update("sessions", "s1", {"preguntaPendiente": pendiente}, 1)

    cfg = config(tmp_path)  # la sencilla pide Objetivos además del Feed
    registro = Registro([m.extension(cfg) for m in (mazo_ext, objetivos_ext)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, barra=barra) as url:
        res = guion("feed_piezas_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == [] and res["sencilla"] == (barra == "sencilla")
    assert res["recordatorio"] == 1
    assert res["pulgares"] == 2
    assert res["campos"] == 0 and res["cerrada"] == 0
    assert res["cuadro"]["enviar"] and res["cuadro"]["cabe"] and res["cuadro"]["equis"] >= 44
    assert res["envia"] == "Enviar y cerrar"
    assert res["desnivel"] <= 2
    assert res["hoja"] <= 1
    assert res["aparta"] == "Deshacer: Apartada · comentario guardado"
    assert (res["guardado"]["voto"], res["guardado"]["comentario"]) == ("dislike", "Falta el menú")
    (valoracion,) = store.query("valoraciones", [])
    assert valoracion["data"]["comentario"] == "Falta el menú"


@pytest.mark.parametrize("preguntas", [1, 2])  # dos: dos publicaciones, cada una con su línea
def test_la_carta_que_vence_dice_que_saldra_sin_desplegarla(tmp_path: Path, preguntas: int) -> None:
    store = Store(tmp_path / "t.db")
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    pregunta = {
        "question": "¿Qué color ponemos al botón principal?",
        "header": "Color",
        "reversible": True,
        "por_que": {"tipo": "gusto", "texto": "Es tu marca."},
        "desbloquea": "Se termina la página.",
        "si_no": "No pasa nada.",
        "options": [{"label": "Azul (Recomendada)"}, {"label": "Verde"}],
    }
    store.set("sessions", "s1", {"scope": "demo", "title": "Página", "createdAt": at}, None)
    otra = {**pregunta, "question": "¿Y el tamaño?", "header": "Talla"}
    paso = {"id": "t1", "pregunta": [pregunta, otra][:preguntas]}
    store.set("runs", "r1", {"session": "s1", "status": "done", "steps": [paso]}, None)
    pendiente = {"run": "r1", "tool": "t1", "at": at}
    store.update("sessions", "s1", {"preguntaPendiente": pendiente}, 1)
    store.set("config", "vencimientos", {"activo": True}, None)

    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion("feed_vence_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == []
    for cartas in res["vistas"]:
        assert len(cartas) == preguntas
    for carta in (c for cartas in res["vistas"] for c in cartas):
        assert carta["lineas"] == ["Si no contestas, mañana sale «Azul»"]
        assert carta["encima"] and not carta["repetida"]
        assert carta["alto"] <= 0.9 * carta["pantalla"]
