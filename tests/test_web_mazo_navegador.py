"""El Mazo de cartas del paquete, en un navegador real y sin extensiones.

Portada de montones, carta, «Deshacer» y lo que usa la voz, con datos ficticios y neutros. Es lo que
tiene el repo oficial de la bandeja: el Mazo funciona solo con los tres tipos de carta del núcleo
(pregunta, sí / no y demostración). Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


def _tarea(
    store: Store, tid: str, scope: str, titulo: str, opciones: list[str], horas: int
) -> None:
    at = (datetime.now(UTC) - timedelta(hours=horas)).isoformat(timespec="seconds")
    store.set(
        "tasks",
        tid,
        {
            "scope": scope,
            "status": "blocked-question",
            "title": titulo,
            "question": {
                "to": "yo",
                "text": f"¿{titulo}?",
                "options": opciones,
                "at": at.replace("+00:00", "Z"),
            },
        },
        None,
    )


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("mazo")
    store = Store(tmp / "t.db")
    _tarea(
        store, "PRJ-1", "demo", "Activar el cobro", ["A) Sí: lo activamos", "B) No: esperamos"], 5
    )
    _tarea(
        store,
        "PRJ-2",
        "demo",
        "Elegir el dominio",
        ["A) uno.example", "B) dos.example", "C) tres.example"],
        4,
    )
    _tarea(store, "PRJ-3", "otro", "Publicar la guía", ["A) Sí", "B) No"], 3)
    with servidor(
        tmp, store, RunnerFalso(store), registro=Registro([extension(config(tmp))])
    ) as url:
        salida = guion("mazo_navegador.js", url, carpeta_capturas(tmp))
    return salida


def test_la_portada_es_la_del_mazo_con_un_monton_por_proyecto(res: dict[str, Any]) -> None:
    assert res["errores"] == []
    assert res["vista"] == "cartas"  # el Mazo es la pestaña que se abre
    assert sorted(res["montones"]) == [["demo", 2], ["otro", 1]]
    assert "3" in res["cuenta"]


def test_sin_extensiones_solo_hay_los_tipos_del_nucleo(res: dict[str, Any]) -> None:
    assert set(res["sinExtension"]["tipos"]) <= {"pregunta", "sino", "accion", "demostracion"}
    assert res["sinExtension"]["ext"] == "function"  # el gancho para extensiones está puesto


def test_la_carta_de_si_no_se_abre_con_sus_respuestas(res: dict[str, Any]) -> None:
    assert res["carta"]["tipo"] == "sino"
    assert res["carta"]["titulo"]
    assert {"si", "no"} <= set(res["carta"]["respuestas"])


def test_deshacer_devuelve_la_carta_y_no_envia_nada(res: dict[str, Any]) -> None:
    assert res["aviso"].startswith("Deshacer: ")
    assert res["barra"] == 0  # nada flota abajo: solo el ↶ de arriba
    assert res["vuelve"] is True
    assert res["trasDeshacer"] == res["antes"]


def test_pasada_la_ventana_la_respuesta_sale_y_la_tarea_deja_de_esperar(
    res: dict[str, Any],
) -> None:
    assert len(res["tras"]) == len(res["antes"]) - 1


def test_la_voz_encuentra_en_la_pagina_lo_que_usa_del_mazo(res: dict[str, Any]) -> None:
    assert res["voz"] is not None
    assert set(res["voz"]["funciones"]) == {
        "estado",
        "abrir",
        "orden",
        "retener",
        "soltar",
        "deshacer",
        "cerrar",
    }


def test_mostrar_trae_las_cartas_que_quedaron_fuera_por_las_preferencias(
    res: dict[str, Any],
) -> None:
    assert res["fuera"]["texto"].startswith("1 fuera por tus preferencias")
    assert res["fuera"]["antes"] == ["otro"]
    assert res["fuera"]["tras"] == ["demo", "otro"]
    assert res["fuera"]["guardadas"] == []


def test_el_boton_principal_se_lee_con_el_puntero_encima(res: dict[str, Any]) -> None:
    assert min(res["contrasteEncima"].values()) >= 4.5, res["contrasteEncima"]


def test_recargar_con_la_respuesta_sin_confirmar_no_repite_la_carta(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    _tarea(store, "PRJ-1", "demo", "Elegir el dominio", ["A) uno.example", "B) dos.example"], 4)
    _tarea(store, "PRJ-2", "otro", "Publicar la guía", ["A) Sí", "B) No"], 3)
    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion("feed_recarga_navegador.js", url, carpeta_capturas(tmp_path))
    assert res["errores"] == []
    assert res["trasRecargar"] == 0 and res["entregada"] == 0
    assert res["apuntadas"] == "[]"
    tarea = store.get("tasks", "PRJ-1")
    assert tarea is not None and tarea["data"]["status"] != "blocked-question"
