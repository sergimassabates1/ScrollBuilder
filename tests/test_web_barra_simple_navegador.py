"""La barra sencilla y el micrófono del móvil (SB-650 y SB-617), en un navegador real a 375 y 1280, en
español y en inglés. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import circulo_ext, demos_ext, mazo_ext, objetivos_ext, plugins_ext, reunion_ext
from bandeja.extensiones import Registro
from bandeja.store import Store

pytestmark = requiere_playwright


def _correr(tmp: Path, idioma: str) -> dict[str, Any]:
    store = Store(tmp / "t.db")
    store.set("config", "barra", {"simple": False, "ofrecer": True}, None)
    for i, (sid, nombre) in enumerate((("demo", "Guardería Sol"), ("taller", "Taller Ruiz")), 1):
        store.set("scopes", sid, {"name": nombre, "color": "#2a78d6", "order": i}, None)
    pregunta = {"to": "yo", "text": "¿Subimos el precio en enero?", "options": ["Sí", "No"]}
    tarea = {"scope": "taller", "status": "blocked-question", "title": "Precio"}
    store.set("tasks", "PRJ-1", {**tarea, "question": pregunta}, None)
    cfg = config(tmp).model_copy(update={"idioma": idioma})
    modulos = [mazo_ext, objetivos_ext, demos_ext, circulo_ext, plugins_ext]
    if idioma == "es":
        modulos.append(reunion_ext)
    registro = Registro([m.extension(cfg) for m in modulos])
    runner = RunnerFalso(store)
    with servidor(tmp, store, runner, registro=registro, cfg=cfg) as url:
        res = guion("barra_simple_navegador.js", url, carpeta_capturas(tmp), extra=[idioma])
    res["sesiones"] = [d["data"] for d in store.list("sessions")]
    return res


@pytest.fixture(scope="module")
def es(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    return _correr(tmp_path_factory.mktemp("barra_es"), "es")


def test_sin_un_si_la_barra_no_cambia_y_con_probar_si(es: dict[str, Any]) -> None:
    """Si a quien ya usaba la app le cambia la barra sola, o «Probar» no la cambia o vuelve a preguntar."""
    assert es["antes"] == {
        "barra": ["Feed", "Chat", "En directo", "Más"],
        "mic": False,
        "oferta": 1,
    }
    assert es["probada"] == {
        "barra": ["Feed", "Proyectos", "Reuniones", "Más"],
        "mic": True,
        "oferta": 0,
    }


def test_toda_vista_se_abre_en_dos_toques_con_el_interruptor_en_los_dos_lados(
    es: dict[str, Any],
) -> None:
    """Si al reordenar «Más» una vista se queda sin ningún sitio desde el que abrirla."""
    assert es["faltan_sencilla"] == [] and es["faltan_de_siempre"] == []
    assert es["de_siempre"] == ["Feed", "Chat", "En directo", "Más"]


def test_el_microfono_no_tapa_nada_y_se_pide_al_proyecto_elegido(es: dict[str, Any]) -> None:
    """Si el botón tapa una respuesta, o el mensaje sale a un proyecto distinto del que se ve."""
    assert es["tapa"] == {"390x844": False, "375x667": False, "con_linea": False}
    assert es["pides"] == ["Pides a: Taller Ruiz", "Pides a: Guardería Sol"]
    assert [s["scope"] for s in es["sesiones"]] == ["demo"]


def test_reuniones_apagada_por_la_persona_deja_su_sitio_a_demos(es: dict[str, Any]) -> None:
    """Si al quitar Reuniones a propósito sigue en la barra o queda un hueco."""
    assert es["quitada"] == ["Feed", "Proyectos", "Demos", "Más"]


def test_el_punto_de_proyectos_sale_solo_con_aviso(es: dict[str, Any]) -> None:
    """Si el punto de «Proyectos» sale sin nada parado o no sale cuando lo hay."""
    assert es["punto"] == [False, True]


def test_en_el_ordenador_hay_nombres_chat_y_no_hay_microfono(es: dict[str, Any]) -> None:
    """Si en el ordenador se pierde Chat, los nombres no se ven o sale el micrófono."""
    assert es["pc"] == {
        "barra": ["Feed", "Proyectos", "Chat", "Reuniones", "Más"],
        "mic": False,
        "nombres": True,
    }
    assert es["errores"] == []


def test_en_ingles_y_sin_el_plugin_reuniones_lleva_a_encenderlo(tmp_path: Path) -> None:
    """Si sin el plugin la entrada desaparece o da error, o la app en inglés habla en español."""
    r = _correr(tmp_path, "en")
    assert r["probada"]["barra"] == ["Feed", "Projects", "Meetings", "More"]
    assert r["pides"][0].startswith("Asking:") and r["errores"] == []
    assert "reunion_ext" in r["apagada"] and "not switched on" in r["apagada"]
