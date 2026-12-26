"""Lo contestado en el Feed no se pierde al recargar o cerrar antes de que acabe «Deshacer».

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import mazo_ext, objetivos_ext
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright

CASOS = (
    "deshecha",
    "recarga",
    "cierre",
    "lenta",
    "lentaCierre",
    "sinRed",
    "tarea",
    "objetivo",
    "valorada",
)


def _sembrar(store: Store) -> None:
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    opciones = [{"label": "Publicar ya"}, {"label": "Esperar al lunes"}]
    for k in range(1, 10):
        texto = f"Pregunta {k}: ¿publicamos la página?"
        pregunta = [{"question": texto, "header": "Decisión", "options": opciones}]
        store.set("sessions", f"c{k}", {"scope": "demo", "title": f"C{k}", "createdAt": at}, None)
        paso = {"id": f"t{k}", "pregunta": pregunta}
        store.set("runs", f"q{k}", {"session": f"c{k}", "status": "done", "steps": [paso]}, None)
        pendiente = {"run": f"q{k}", "tool": f"t{k}", "at": at}
        store.update("sessions", f"c{k}", {"preguntaPendiente": pendiente}, 1)
    store.set(
        "tasks",
        "PRJ-1",
        {
            "scope": "demo",
            "status": "blocked-question",
            "title": "Activar el cobro",
            "question": {
                "to": "yo",
                "text": "¿Activar el cobro?",
                "options": ["Sí", "No"],
                "at": at,
            },
        },
        None,
    )
    store.set(
        "goals",
        "g1",
        {
            "scope": "demo",
            "title": "Cien visitas",
            "status": "propuesto",
            "decidedBy": "cpo",
            "horizon": "semana",
        },
        None,
    )
    visual = {
        "id": "u",
        "clase": "url",
        "url": "https://demo.example/",
        "titulo": "Demo de la portada",
    }
    fin = {"id": "rv", "endedAt": at}
    store.set("sessions", "sv", {"scope": "demo", "title": "Portada", "lastRun": fin}, None)
    run = {"session": "sv", "status": "done", "endedAt": at, "steps": [{"visual": visual}]}
    store.set("runs", "rv", run, None)


def _correr(tmp_path_factory: pytest.TempPathFactory, parte: str) -> Iterator[dict[str, Any]]:
    tmp = tmp_path_factory.mktemp(parte)
    store = Store(tmp / "t.db")
    _sembrar(store)
    cfg = config(tmp)
    registro = Registro([mazo_ext.extension(cfg), objetivos_ext.extension(cfg)])
    runner = RunnerFalso(store)
    with servidor(tmp, store, runner, registro=registro) as url:
        capturas = carpeta_capturas(tmp)
        res = guion("feed_recargar_navegador.js", url, capturas, timeout=150, extra=[parte])
        yield {**res, "store": store, "prompts": runner.prompts}


@pytest.fixture(scope="module")
def corrida(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    yield from _correr(tmp_path_factory, "irse")


@pytest.fixture(scope="module")
def salida(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    yield from _correr(tmp_path_factory, "salir")


def _contestadas(store: Store) -> list[str]:
    return sorted(r["data"]["respondeA"] for r in store.list("runs") if r["data"].get("respondeA"))


@pytest.mark.parametrize("caso", CASOS)
def test_nada_queda_sin_enviar_en_el_dispositivo(corrida: dict[str, Any], caso: str) -> None:
    assert corrida["errores"] == []
    assert corrida["casos"][caso] == {"guardados": 0, "sinEnviar": 0}


def test_cada_respuesta_llega_una_vez_y_la_deshecha_no(corrida: dict[str, Any]) -> None:
    store: Store = corrida["store"]
    assert _contestadas(store) == ["t2", "t3", "t4", "t5", "t6"]
    assert len(corrida["prompts"]) == 5 + 1  # y la de la tarea, que la reanuda


def test_la_tarea_el_objetivo_y_la_valoracion_quedan_guardados(corrida: dict[str, Any]) -> None:
    store: Store = corrida["store"]
    tarea, objetivo = store.get("tasks", "PRJ-1"), store.get("goals", "g1")
    assert tarea is not None and tarea["data"]["status"] != "blocked-question"
    assert objetivo is not None and objetivo["data"]["status"] == "activo"
    assert len(store.list("veredictos")) == 1 and len(store.list("valoraciones")) == 1


def test_cerrar_sesion_envia_antes_y_avisa_de_cada_respuesta_que_no_sale(
    salida: dict[str, Any],
) -> None:
    assert salida["errores"] == []
    assert salida["casos"]["salir"] == {"guardados": 0, "sinEnviar": 0}
    esperado = {"avisos": [True, True], "antes": [0, True], "salidas": 1, "quedan": 0}
    assert salida["salirSinRed"] == esperado
    assert _contestadas(salida["store"]) == ["t7", "t8"]  # la 9 se borró con su aviso


def test_lo_grande_sale_y_lo_de_hace_dias_se_ofrece(salida: dict[str, Any]) -> None:
    assert salida["grande"] is True
    assert salida["vieja"] == {"reenviada": False}
